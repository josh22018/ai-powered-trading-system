"""
News Agent — periodically fetches headlines for each tracked ticker
from Google News RSS. No API key required.

Stores up to max_headlines per ticker in EngineState.news.
Also nudges the sentiment score toward the article tone using TextBlob.
"""
from __future__ import annotations

import asyncio
import logging
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any, Dict, List

from config import get as cfg
from shared.state import EngineState

log = logging.getLogger(__name__)

# Friendly search phrases that produce better results than raw ticker codes
_TICKER_QUERY: Dict[str, str] = {
    'RELIANCE':   'Reliance Industries NSE stock',
    'HDFCBANK':   'HDFC Bank NSE stock',
    'TCS':        'TCS Tata Consultancy NSE stock',
    'INFY':       'Infosys NSE stock',
    'SBIN':       'State Bank India SBI NSE',
    'ICICIBANK':  'ICICI Bank NSE stock',
    'BHARTIARTL': 'Bharti Airtel NSE stock',
    'WIPRO':      'Wipro NSE stock',
}

_RSS = 'https://news.google.com/rss/search?q={q}&hl=en-IN&gl=IN&ceid=IN:en'
_HEADERS = {'User-Agent': 'Mozilla/5.0 (compatible; KairosX/1.0)'}


def _sentiment_score(text: str) -> float:
    """Return a polarity score in [-1, +1] using TextBlob (best-effort)."""
    try:
        from textblob import TextBlob
        return round(TextBlob(text).sentiment.polarity, 3)
    except Exception:
        return 0.0


def _fetch(ticker: str, max_items: int) -> List[Dict[str, Any]]:
    """Blocking fetch — run in a thread pool."""
    query = _TICKER_QUERY.get(ticker, f'{ticker} NSE India stock')
    url   = _RSS.format(q=urllib.parse.quote(query))
    try:
        req = urllib.request.Request(url, headers=_HEADERS)
        with urllib.request.urlopen(req, timeout=12) as resp:
            raw = resp.read()
        root  = ET.fromstring(raw)
        items = root.findall('.//item')
        out   = []
        for item in items[:max_items]:
            title = item.findtext('title') or ''
            link  = item.findtext('link')  or ''
            pub   = item.findtext('pubDate') or ''
            # Google appends "- Source Name" to titles
            source = ''
            if ' - ' in title:
                title, source = title.rsplit(' - ', 1)
            score = _sentiment_score(title)
            out.append({
                'title':     title.strip(),
                'source':    source.strip(),
                'link':      link.strip(),
                'published': pub.strip(),
                'sentiment': score,
                'fetched_at': round(time.time()),
            })
        return out
    except Exception as exc:
        log.debug('News fetch failed for %s: %s', ticker, exc)
        return []


class NewsAgent:
    def __init__(self, state: EngineState) -> None:
        self._state    = state
        self._interval = cfg('news', 'refresh_interval', 300)
        self._max      = cfg('news', 'max_headlines', 5)

    async def run(self) -> None:
        log.info('News agent started.')
        self._state.emit('news', 'Agent started — first fetch in progress.')
        loop = asyncio.get_event_loop()
        while True:
            try:
                await self._tick(loop)
            except asyncio.CancelledError:
                self._state.emit('news', 'Agent stopped.')
                return
            except Exception as exc:
                log.warning('News tick error: %s', exc)
            await asyncio.sleep(self._interval)

    async def _tick(self, loop: asyncio.AbstractEventLoop) -> None:
        for ticker in self._state.tickers:
            articles = await loop.run_in_executor(None, _fetch, ticker, self._max)
            if articles:
                self._state.news[ticker] = articles
                self._state.emit('news', f'{ticker}: {len(articles)} headlines fetched')
            # Small gap between ticker fetches to avoid hammering the endpoint
            await asyncio.sleep(1.0)
