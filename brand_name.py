"""
PROIECT: Brand-Match - Clustering de Logo-uri (Versiune Finală)
Autor: (Numele tău)
Data: 17 Noiembrie 2025

Instalare (requirements.txt):
pandas
pyarrow
aiohttp
aiofiles
beautifulsoup4
Pillow
imagehash
networkx
playwright
cairosvg
"""

import pandas as pd
import asyncio
import aiohttp
import aiofiles
from bs4 import BeautifulSoup
from PIL import Image, ImageOps
import imagehash
import networkx as nx
import io
import json
from urllib.parse import urljoin, urlparse
from playwright.async_api import async_playwright
import io  # Asigură-te că io este importat (probabil e deja)


# --- Configurare Globală ---
# Pragul pentru Distanța Hamming. 0 = identic. <= 5 = foarte similar.
HAMMING_DISTANCE_THRESHOLD = 5
# Concurența pentru Faza Rapidă (HTML)
CONCURRENT_FAST_REQUESTS = 100
# Concurența pentru Faza Lentă (Browser) - SĂ FIE MAI MICĂ!
CONCURRENT_SLOW_REQUESTS = 10
# Timeout pentru fiecare cerere web (30 secunde)
REQUEST_TIMEOUT = 30
# Dimensiunea standard la care normalizăm toate logo-urile
LOGO_NORM_SIZE = (64, 64)
# User-Agent pentru a evita blocarea
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/107.0.0.0 Safari/537.36"
}

# Structură pentru a stoca rezultatele
# (logo_url, pash, error_message)
processing_results = {}

# --- FAZA 1: FUNCȚII DE EXTRACȚIE ---


def get_google_favicon_url(domain):
    """Faza 1c (Fallback): Returnează URL-ul API-ului Google Favicon."""
    # Cerem o dimensiune mare pentru calitate
    return f"https://www.google.com/s2/favicons?domain={domain}&sz=128"


async def fetch_html_fast(session, domain, semaphore):
    """Faza 1a (Rapidă): Încearcă să descarce HTML-ul brut."""
    urls_to_try = [f"https://{domain}", f"http://{domain}"]
    async with semaphore:
        for url in urls_to_try:
            try:
                # Folosim un timeout mai agresiv (mai scurt) pentru faza rapidă
                async with session.get(
                    url, headers=HEADERS, timeout=10, ssl=False
                ) as response:
                    if response.status == 200:
                        return (
                            await response.text(),
                            url,
                        )  # Returnează conținutul și URL-ul de bază
            except Exception as e:
                continue  # Încearcă următorul URL
    return None, None


async def fetch_html_slow(browser, domain, semaphore):
    """
    Faza 1b (Lentă, V4 - Căutare CSS): Folosește browser-ul ascuns
    pentru a căuta logo-uri în <img> ȘI în CSS (background-image).
    """
    urls_to_try = [f"https://{domain}", f"http://{domain}"]
    page = None

    # Scriptul JS care va rula în pagină
    # Caută URL-ul din 'background-image'
    js_script = r"""
    (function() {
        const selectors = [
            '[class*="logo"]', '[id*="logo"]',
            '[class*="brand"]', '[id*="brand"]',
            '[class*="header__logo"]', '[id*="header__logo"]',
            '[class*="site-logo"]', '[id*="site-logo"]'
        ];
        try {
            const elements = document.querySelectorAll(selectors.join(', '));
            for (const el of elements) {
                if (el) {
                    const style = window.getComputedStyle(el);
                    const bgImage = style.backgroundImage;
                    if (bgImage && bgImage !== 'none' && bgImage.includes('url')) {
                        const match = bgImage.match(/url\(['"]?(.+?)['"]?\)/);
                        if (match && match[1]) {
                            // Am găsit un URL, îl returnăm
                            return match[1];
                        }
                    }
                }
            }
        } catch (e) {
            // E posibil ca unele 'style' să dea eroare
        }
        return null; // Nu am găsit nimic
    })();
    """

    async with semaphore:
        for url in urls_to_try:
            try:
                page = await browser.new_page(
                    user_agent=HEADERS["User-Agent"],
                    java_script_enabled=True,
                    ignore_https_errors=True,
                )

                await stealth_async(page)

                await page.goto(
                    url, wait_until="networkidle", timeout=REQUEST_TIMEOUT * 1000
                )

                await page.evaluate(
                    "window.scrollBy(0, document.body.scrollHeight / 3)"
                )
                await page.wait_for_timeout(500)

                # --- LOGICA NOUĂ ---
                # 1. Încercăm să găsim un logo CSS
                css_logo_url = await page.evaluate(js_script)

                if css_logo_url:
                    # Am găsit! Returnăm URL-ul CSS și ignorăm HTML-ul
                    await page.close()
                    # Returnăm (URL-ul CSS, Niciun HTML, URL-ul de bază)
                    return (css_logo_url, None, url)

                # 2. Nu am găsit logo CSS, extragem HTML-ul ca de obicei
                html_content = await page.content()
                await page.close()
                # Returnăm (Niciun URL CSS, HTML-ul, URL-ul de bază)
                return (None, html_content, url)

            except Exception as e:
                # print(f"Eroare la {url}: {e}")
                continue
            finally:
                if page and not page.is_closed():
                    await page.close()

    # Eșec total pentru acest domeniu
    return (None, None, None)


def find_logo_url_v2(html_content, base_url):
    """
    Faza 1 (V2 - Euristica Îmbunătățită): Caută URL-ul logo-ului în HTML.
    Acum caută și 'brand', 'data-src' și prioritizează mai bine.
    """
    if not html_content:
        return None

    soup = BeautifulSoup(html_content, "html.parser")

    # Lista de priorități
    selectors = [
        ("meta", {"property": "og:image"}),
        ("link", {"rel": "apple-touch-icon"}),
        ("link", {"rel": "icon", "sizes": lambda x: x and "192" in x}),
        ("link", {"rel": "shortcut icon"}),
        ("link", {"rel": "icon"}),
    ]

    # Căutare bazată pe tag-uri prioritare
    for tag, attrs in selectors:
        element = soup.find(tag, attrs)
        if element:
            href_key = "content" if tag == "meta" else "href"
            if element.get(href_key):
                return urljoin(base_url, element[href_key])

    # Căutare avansată în <img>
    keywords = ["logo", "brand", "identity", "header"]
    for img in soup.find_all("img"):
        # Combinăm toate atributele text într-un singur string
        text_data = " ".join(
            [
                img.get("src", ""),
                img.get("alt", ""),
                str(img.get("class", "")),
                str(img.get("id", "")),
            ]
        ).lower()

        if any(keyword in text_data for keyword in keywords):
            # Prioritizăm sursele lazy-load (data-src) dacă există
            src = img.get("data-src") or img.get("data-lazy-src") or img.get("src")
            if src:
                return urljoin(base_url, src)

    return None  # Nu am găsit nimic


def get_google_favicon_url(domain):
    """Faza 1c (Fallback): Returnează URL-ul API-ului Google Favicon."""
    # Cerem o dimensiune mare pentru calitate
    return f"https://www.google.com/s2/favicons?domain={domain}&sz=128"


# --- FAZA 2: PROCESARE IMAGINE ---


async def hash_bitmap_with_aiohttp(session, domain, logo_url, semaphore):
    """
    Faza 2 (Bitmap-uri): Descarcă și procesează imagini rapide (PNG/JPG)
    folosind aiohttp.
    """
    if not logo_url:
        processing_results[domain] = (logo_url, None, "No logo URL found")
        return

    async with semaphore:
        try:
            async with session.get(
                logo_url, headers=HEADERS, timeout=REQUEST_TIMEOUT, ssl=False
            ) as response:
                if response.status != 200:
                    raise Exception(f"HTTP Status {response.status}")

                image_data = await response.read()

                if b"<svg" in image_data[:100]:
                    raise Exception("Job for SVG processor, not bitmap")

                image_bytes = io.BytesIO(image_data)

                with Image.open(image_bytes) as img:
                    if img.mode == "RGBA" or img.mode == "P":
                        background = Image.new("RGB", img.size, (255, 255, 255))
                        background.paste(img, mask=img.convert("RGBA").split()[3])
                        img = background

                    img = img.convert("L")
                    img = img.resize(LOGO_NORM_SIZE, Image.Resampling.LANCZOS)

                    hash_val = imagehash.phash(img)
                    processing_results[domain] = (logo_url, str(hash_val), None)

        except Exception as e:
            processing_results[domain] = (logo_url, None, str(e))


async def hash_svg_with_playwright(browser, domain, logo_url, semaphore):
    """
    Faza 2 (SVG-uri): Folosește Playwright pentru a randa un SVG,
    a-i face screenshot (ca PNG) și a genera hash-ul.
    """
    async with semaphore:
        page = None
        try:
            page = await browser.new_page()
            # Mergem direct la URL-ul SVG-ului
            await page.goto(
                logo_url, wait_until="networkidle", timeout=REQUEST_TIMEOUT * 1000
            )

            # Găsim elementul <svg> de pe pagină
            svg_element = await page.query_selector("svg")
            if not svg_element:
                raise Exception("No <svg> element found on page")

            # Facem screenshot doar la acel element
            image_data = await svg_element.screenshot(type="png")

            # --- De aici, procesul de Hashing cu Pillow e identic ---
            image_bytes = io.BytesIO(image_data)
            with Image.open(image_bytes) as img:
                if img.mode == "RGBA" or img.mode == "P":
                    background = Image.new("RGB", img.size, (255, 255, 255))
                    background.paste(img, mask=img.convert("RGBA").split()[3])
                    img = background

                img = img.convert("L")
                img = img.resize(LOGO_NORM_SIZE, Image.Resampling.LANCZOS)

                hash_val = imagehash.phash(img)
                processing_results[domain] = (logo_url, str(hash_val), None)

        except Exception as e:
            processing_results[domain] = (logo_url, None, str(e))
        finally:
            if page:
                await page.close()


# --- FAZA 3: CLUSTERING ---


def build_clusters(results):
    """Faza 3: Construiește grupurile folosind Teoria Grafurilor."""
    print("Faza 3: Se construiesc clusterele (grupurile)...")

    # Filtrăm domeniile care au un hash valid
    valid_domains = {d: r[1] for d, r in results.items() if r[1] is not None}
    domain_list = list(valid_domains.keys())

    G = nx.Graph()
    G.add_nodes_from(domain_list)

    # O(N^2) - Aici se poate optimiza cu VP-Trees pentru miliarde
    for i in range(len(domain_list)):
        for j in range(i + 1, len(domain_list)):
            domain1 = domain_list[i]
            domain2 = domain_list[j]

            hash1 = imagehash.hex_to_hash(valid_domains[domain1])
            hash2 = imagehash.hex_to_hash(valid_domains[domain2])

            # Calcul Distanța Hamming
            distance = hash1 - hash2

            if distance <= HAMMING_DISTANCE_THRESHOLD:
                # Logo-urile sunt similare, adăugăm o muchie
                G.add_edge(domain1, domain2)

    # Extragem Clusterele (Componente Conexe)
    clusters = list(nx.connected_components(G))

    # Formatăm output-ul
    grouped_output = []
    for i, cluster_nodes in enumerate(clusters):
        # Alegem un domeniu reprezentativ pentru a afișa hash-ul și URL-ul
        representative = list(cluster_nodes)[0]
        hash_val = valid_domains[representative]
        logo_url = results[representative][0]

        group = {
            "group_id": i + 1,
            "representative_logo_url": logo_url,
            "representative_phash": hash_val,
            "count": len(cluster_nodes),
            "domains": list(cluster_nodes),
        }
        grouped_output.append(group)

    return grouped_output


# --- ORCHESTRARE ---


async def run_pipeline(domains):
    """
    Orchestrează procesul hibrid:
    1a. Faza Rapidă (aiohttp) pe TOATE domeniile.
    1b. Faza Lentă (playwright-stealth) DOAR pe eșecuri (caută <img> și CSS).
    1c. Faza Fallback (Google API) DOAR pe eșecurile Fazei 1b.
    2.  Faza 2 (Descărcare) pe toate rezultatele combinate.
    """

    semaphore_fast = asyncio.Semaphore(CONCURRENT_FAST_REQUESTS)
    semaphore_slow = asyncio.Semaphore(CONCURRENT_SLOW_REQUESTS)

    logo_urls_found = {}  # Format: { domain: logo_url }
    failed_domains_pass_1 = []
    failed_domains_pass_2 = []

    # --- Faza 1a (Rapidă) ---
    print(f"Faza 1a (Rapidă): Se scanează {len(domains)} domenii cu HTML simplu...")
    async with aiohttp.ClientSession(headers=HEADERS) as session:
        tasks_fast = []
        for domain in domains:
            tasks_fast.append(fetch_html_fast(session, domain, semaphore_fast))

        faza_1a_results = await asyncio.gather(*tasks_fast)

        for (html_content, base_url), domain in zip(faza_1a_results, domains):
            if html_content:
                logo_url = find_logo_url_v2(html_content, base_url)
                if logo_url:
                    logo_urls_found[domain] = logo_url
                else:
                    failed_domains_pass_1.append(domain)
            else:
                failed_domains_pass_1.append(domain)

    print(f"--- Faza Rapidă gata: {len(logo_urls_found)} logo-uri găsite.")
    print(
        f"--- Faza 1b (Lentă): Se pornește browser-ul pentru {len(failed_domains_pass_1)} domenii rămase..."
    )

    # --- Faza 1b (Lentă, JS/CSS) ---
    if failed_domains_pass_1:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)

            tasks_slow = []
            for domain in failed_domains_pass_1:
                tasks_slow.append(fetch_html_slow(browser, domain, semaphore_slow))

            faza_1b_results = await asyncio.gather(*tasks_slow)

            await browser.close()

            for (css_logo_url, html_content, base_url), domain in zip(
                faza_1b_results, failed_domains_pass_1
            ):
                if css_logo_url:
                    logo_urls_found[domain] = urljoin(base_url, css_logo_url)
                elif html_content:
                    html_logo_url = find_logo_url_v2(html_content, base_url)
                    if html_logo_url:
                        logo_urls_found[domain] = html_logo_url
                    else:
                        failed_domains_pass_2.append(domain)
                else:
                    failed_domains_pass_2.append(domain)

    print(
        f"--- Faza Lentă gata. Total logo-uri (după Faza 1b): {len(logo_urls_found)}."
    )
    print(
        f"--- Faza 1c (Fallback Google): Se rulează pentru {len(failed_domains_pass_2)} domenii eșuate..."
    )

    # --- Faza 1c (Fallback Google) ---
    # AICI ESTE SCHIMBAREA. Revenim la Google.
    for domain in failed_domains_pass_2:
        logo_urls_found[domain] = get_google_favicon_url(domain)

    print(
        f"--- Faza Fallback gata. Total logo-uri de descărcat: {len(logo_urls_found)}."
    )

    # --- Faza 2: Descărcare și Hashing (Rămâne neschimbată) ---
    print(f"Faza 2: Se descarcă și se generează hash-urile logo-urilor...")
    tasks_bitmap = []
    tasks_svg = []

    async with async_playwright() as p, aiohttp.ClientSession(
        headers=HEADERS
    ) as session:
        browser = await p.chromium.launch(headless=True)

        for domain, logo_url in logo_urls_found.items():
            if not logo_url:
                continue

            is_svg = logo_url.lower().endswith(".svg") or "svg" in logo_url.lower()

            if is_svg:
                tasks_svg.append(
                    hash_svg_with_playwright(browser, domain, logo_url, semaphore_slow)
                )
            else:
                tasks_bitmap.append(
                    hash_bitmap_with_aiohttp(session, domain, logo_url, semaphore_fast)
                )

        print(f"--- Se procesează {len(tasks_bitmap)} imagini bitmap (rapid)...")
        print(
            f"--- Se procesează {len(tasks_svg)} imagini SVG (lent) folosind browser-ul..."
        )

        await asyncio.gather(*tasks_bitmap, *tasks_svg)

        await browser.close()


# --- Main ---


def main():
    # --- Pasul 0: Încărcare Date ---
    try:
        df = pd.read_parquet("logos.snappy.parquet")
        domains = df["domain"].tolist()
        # Curățare rapidă a datelor
        domains = [d for d in domains if d and "." in d]

        # --- LIMITARE PENTRU TEST ---
        # Poți crește numărul sau comenta linia pentru a rula pe toate
        print(
            f"Am găsit {len(domains)} domenii în total. Se procesează primele 100 pentru test..."
        )
        domains = domains[:100]  # Se iau doar primele 100
        # -----------------------------

    except Exception as e:
        print(f"Eroare la citirea logos.snappy.parquet: {e}.")
        print("Asigură-te că fișierul este în același folder cu scriptul.")
        return  # Oprește scriptul dacă fișierul nu poate fi citit

    print(f"Total domenii de procesat (Test): {len(domains)}")

    # Rulăm pipeline-ul
    asyncio.run(run_pipeline(domains))

    # --- Faza 3: Clustering ---
    # Folosim 'processing_results' care a fost populat de run_pipeline
    final_groups = build_clusters(processing_results)

    # Salvarea rezultatelor
    output_filename = "logo_clusters.json"
    with open(output_filename, "w", encoding="utf-8") as f:
        json.dump(final_groups, f, indent=4, ensure_ascii=False)

    print(
        f"\nProcesare finalizată. Rezultatele clusterizării au fost salvate în '{output_filename}'."
    )
    # Afișăm un preview al rezultatelor
    print(json.dumps(final_groups, indent=2))


# De asemenea, asigură-te că ultimele 2 linii din fișier arată așa:
if __name__ == "__main__":
    main()
