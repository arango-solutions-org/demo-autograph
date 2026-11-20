```
from sec_edgar_downloader import Downloader

dl = Downloader("GraphRAGDemo", "demo@example.com")

tickers = ["AAPL", "MSFT", "NVDA"]

for ticker in tickers:
    # 1. Material events (M&A, leadership changes, product announcements)
    dl.get("8-K", ticker, limit=5, download_details=True)
    
    # 2. Board of directors, governance, and executive compensation
    dl.get("DEF 14A", ticker, limit=1, download_details=True)
    
    # 3. Insider transactions (very small, clean XML/HTML files)
    dl.get("4", ticker, limit=5, download_details=True)

    # 4. Institutional holdings (use a fund's CIK, e.g., Berkshire Hathaway)
    dl.get("SC 13D", ticker, limit=3, download_details=True)
```