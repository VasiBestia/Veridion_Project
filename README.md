  # 🎨 Brand-Match: Non-ML Logo Clustering

![Python](https://img.shields.io/badge/Python-3.10%2B-blue?style=for-the-badge&logo=python)
![Playwright](https://img.shields.io/badge/Playwright-Stealth-green?style=for-the-badge&logo=google-chrome)
![Algorithm](https://img.shields.io/badge/Algorithm-Graph%20Theory-orange?style=for-the-badge)

**Brand-Match** is a robust algorithmic pipeline designed to extract, process, and cluster company websites based on the visual similarity of their logos.

The core challenge? **Do it without standard Machine Learning clustering algorithms** (like K-Means or DBSCAN). Instead, this project leverages **Perceptual Hashing (pHash)** and **Graph Theory** to achieve deterministic, explainable grouping.

---

## 🚀 Key Features

* **Hybrid Extraction Engine:** A 3-stage scraping pipeline (Fast HTML → Stealth Browser → API Fallback) to maximize success rates.
* **Advanced Logo Detection:** Capable of finding logos hidden in CSS `background-image` or rendered via complex JavaScript frameworks (React/Angular).
* **Robust SVG Support:** Uses browser-based rendering to convert vector `.svg` logos into comparable bitmaps without unstable system dependencies.
* **Graph-Based Clustering:** Groups brands by modeling them as connected components in a graph based on Hamming Distance.
* **Stealth Mode:** Bypasses standard anti-bot protections (e.g., Cloudflare) using `playwright-stealth`.

---

## ⚙️ How It Works: The Pipeline

The solution processes data in three distinct phases:

### 🔹 Phase 1: The Extraction Sieve
We don't treat all domains equally. To balance speed and precision, we use a "sieve" strategy:
1.  **Phase 1a (Fast):** Scans thousands of domains using `aiohttp` for standard metadata (`og:image`, `apple-touch-icon`). Catches ~30% of targets in seconds.
2.  **Phase 1b (Slow/Stealth):** Spins up headless Chromium instances for failed domains. Injects custom JS to extract logos from CSS and handles dynamic content.
3.  **Phase 1c (Fallback):** Queries external APIs for domains that are dead or heavily protected, ensuring we get *something* for almost every target.

### 🔹 Phase 2: Normalization & Hashing
* **Normalization:** All images are converted to Grayscale, resized to `64x64`, and handled for transparency.
* **SVG Rendering:** Vector logos are rendered via Playwright to ensure pixel-perfect conversion to PNG.
* **Fingerprinting:** We generate a 64-bit **Perceptual Hash (pHash)**. Unlike cryptographic hashes, pHash is robust against minor changes (compression, resolution, color).

### 🔹 Phase 3: Clustering (The "No-ML" Logic)
We construct a graph where:
* **Nodes** = Websites.
* **Edges** = Exist if the Hamming Distance between two logos is ≤ 5.
* **Clusters** = The connected components of this graph.

---

## 🛠️ Tech Stack

* **Language:** Python 3.10+
* **Data:** `Pandas`, `PyArrow`
* **Web & Async:** `aiohttp`, `asyncio`
* **Browser Automation:** `Playwright`, `playwright-stealth`
* **Image Processing:** `Pillow` (PIL), `ImageHash`
* **Math & Graphs:** `NetworkX`

---

## 📦 Installation

1.  **Clone the repository**
    ```bash
    git clone [https://github.com/yourusername/brand-match.git](https://github.com/yourusername/brand-match.git)
    cd brand-match
    ```

2.  **Create a Virtual Environment** (Recommended)
    ```bash
    python -m venv venv
    # Windows
    .\venv\Scripts\activate
    # Mac/Linux
    source venv/bin/activate
    ```

3.  **Install Dependencies**
    ```bash
    pip install pandas pyarrow aiohttp aiofiles beautifulsoup4 Pillow imagehash networkx playwright playwright-stealth
    ```

4.  **Install Browsers**
    ```bash
    playwright install
    ```

---

## 🏃 Usage

1.  Place your input file (`logos.snappy.parquet`) in the root directory.
2.  Run the script:

    ```bash
    python brand_name.py
    ```

3.  **Output:**
    The script will generate `logo_clusters.json`.

    ```json
    [
      {
        "group_id": 1,
        "representative_logo_url": "[https://wurth.com/logo.png](https://wurth.com/logo.png)",
        "representative_phash": "d333333333333333",
        "count": 2,
        "domains": [ "wurth-international.com", "wurth.sk" ]
      }
    ]
    ```

---

## 📊 Results & Analysis

* **Raw Extraction Rate:** ~80%
* **Verified Success Rate:** ~70% (after filtering false positives)

**Note on "The Globe Anomaly":**
During testing, we observed that fallback APIs often return a generic "Earth Globe" icon for unknown domains. This results in a large, artificial cluster of unrelated companies. In a production environment, a **Hash Blacklist** is recommended to filter these specific visual artifacts.

---

## 🔮 Future Improvements

* **Scalability:** Implement **Locality Sensitive Hashing (LSH)** or **VP-Trees** to reduce clustering complexity from O(N^2) to O(N log N) for billion-scale datasets.
* **Data Enrichment:** Integrate commercial APIs (e.g., Veridion, Brandfetch) to handle the "long tail" of dead or deeply protected domains.

---

**Author:** [Your Name]  
**License:** MIT
