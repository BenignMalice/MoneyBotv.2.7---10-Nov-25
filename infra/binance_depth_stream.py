"""
Binance Order Book Depth Stream

Streams 20-level order book depth at 100ms intervals.
Used for liquidity analysis, support/resistance, and void detection.
"""

import asyncio
import json
import websockets
import logging
from typing import Dict, Callable, Optional
from collections import deque
import time

logger = logging.getLogger(__name__)


class BinanceDepthStream:
    """
    Real-time order book depth streaming from Binance.
    
    Provides 20 levels of bids and asks, updated every 100ms.
    Used for:
    - Liquidity void detection
    - Support/resistance identification
    - Order book pressure analysis
    - Institutional positioning
    """
    
    def __init__(self, callback: Callable):
        """
        Initialize depth stream.
        
        Args:
            callback: Function to call with depth updates
                     callback(symbol, depth_data)
        """
        self.callback = callback
        self.connections = {}
        self.running = False
        self.tasks = []
        
        logger.info("📊 BinanceDepthStream initialized")
    
    async def connect(self, symbol: str):
        """Connect to depth stream for a single symbol"""
        # Binance depth stream - 20 levels @ 100ms
        uri = f"wss://stream.binance.com:9443/ws/{symbol.lower()}@depth20@100ms"
        
        retry_count = 0
        max_retries = 3
        
        while self.running and retry_count < max_retries:
            try:
                async with websockets.connect(uri) as ws:
                    logger.info(f"📊 Connected to {symbol.upper()} depth stream")
                    retry_count = 0  # Reset on successful connection
                    
                    async for message in ws:
                        if not self.running:
                            break
                        
                        try:
                            data = json.loads(message)
                            
                            # Parse depth data
                            depth = {
                                "symbol": symbol.upper(),
                                "timestamp": time.time(),
                                "bids": [[float(price), float(qty)] for price, qty in data.get("bids", [])],
                                "asks": [[float(price), float(qty)] for price, qty in data.get("asks", [])],
                                "last_update_id": data.get("lastUpdateId")
                            }
                            
                            # Call callback with parsed depth
                            await self.callback(symbol.upper(), depth)
                            
                        except json.JSONDecodeError as e:
                            logger.warning(f"Failed to parse depth message for {symbol}: {e}")
                        except Exception as e:
                            logger.error(f"Error processing depth for {symbol}: {e}")
                            
            except websockets.exceptions.ConnectionClosed:
                if self.running:
                    retry_count += 1
                    logger.warning(f"⚠️ {symbol.upper()} depth connection closed, retrying ({retry_count}/{max_retries})...")
                    await asyncio.sleep(2 ** retry_count)  # Exponential backoff
            except Exception as e:
                if self.running:
                    retry_count += 1
                    logger.error(f"❌ {symbol.upper()} depth error: {e}, retrying ({retry_count}/{max_retries})...")
                    await asyncio.sleep(2 ** retry_count)
        
        if retry_count >= max_retries:
            logger.error(f"❌ {symbol.upper()} depth stream failed after {max_retries} retries")
    
    async def start(self, symbols: list, background: bool = True):
        """
        Start depth streams for multiple symbols.
        
        Args:
            symbols: List of symbols to stream (e.g., ["btcusdt", "ethusdt"])
            background: If True, runs in background (returns immediately)
        """
        self.running = True
        
        logger.info(f"🚀 Starting depth streams for {len(symbols)} symbols")
        
        # Create connection tasks
        self.tasks = [asyncio.create_task(self.connect(sym)) for sym in symbols]
        
        if not background:
            # Wait for all tasks (blocking)
            await asyncio.gather(*self.tasks)
        else:
            # Return immediately, tasks run in background
            logger.info(f"✅ Depth streams running in background")
    
    def stop(self):
        """Stop all depth streams"""
        logger.info("🛑 Stopping depth streams...")
        self.running = False
        
        # Cancel all tasks
        for task in self.tasks:
            if not task.done():
                task.cancel()
        
        logger.info("✅ Depth streams stopped")


class OrderBookAnalyzer:
    """
    Analyze order book depth for trading signals.
    
    Features:
    - Liquidity void detection
    - Order book imbalance
    - Support/resistance levels
    - Bid/ask pressure
    """
    
    def __init__(self, history_size: int = 10):
        """
        Initialize analyzer.
        
        Args:
            history_size: Number of depth snapshots to keep per symbol
        """
        self.depth_history = {}  # symbol -> deque of depth snapshots
        self.history_size = history_size
        
        logger.info(f"📊 OrderBookAnalyzer initialized (history={history_size})")
    
    def update(self, symbol: str, depth: Dict):
        """Update depth history for a symbol"""
        if symbol not in self.depth_history:
            self.depth_history[symbol] = deque(maxlen=self.history_size)
        
        self.depth_history[symbol].append(depth)
    
    def get_latest_depth(self, symbol: str) -> Optional[Dict]:
        """Get latest depth snapshot"""
        if symbol in self.depth_history and len(self.depth_history[symbol]) > 0:
            return self.depth_history[symbol][-1]
        return None
    
    def calculate_imbalance(self, symbol: str, levels: int = 5) -> Optional[float]:
        """
        Calculate bid/ask imbalance ratio.
        
        Imbalance > 1.0: More bids (bullish pressure)
        Imbalance < 1.0: More asks (bearish pressure)
        
        Args:
            symbol: Trading symbol
            levels: Number of levels to analyze (default 5)
        
        Returns:
            Imbalance ratio (bid_volume / ask_volume) or None
        """
        depth = self.get_latest_depth(symbol)
        if not depth:
            return None
        
        bids = depth["bids"][:levels]
        asks = depth["asks"][:levels]
        
        bid_volume = sum(qty for _, qty in bids)
        ask_volume = sum(qty for _, qty in asks)
        
        if ask_volume == 0:
            return None
        
        return bid_volume / ask_volume
    
    def detect_liquidity_voids(self, symbol: str, threshold: float = 2.0) -> list:
        """
        Detect liquidity voids in order book.
        
        A void occurs when gap between price levels > threshold * avg gap.
        
        Args:
            symbol: Trading symbol
            threshold: Multiplier for average gap (2.0 = 2x normal)
        
        Returns:
            List of void zones: [{"side": "bid/ask", "price_from": X, "price_to": Y, "gap": Z}]
        """
        depth = self.get_latest_depth(symbol)
        if not depth:
            return []
        
        voids = []
        
        # Check bids for voids (descending prices)
        bids = depth["bids"]
        if len(bids) >= 3:
            gaps = [bids[i][0] - bids[i+1][0] for i in range(len(bids)-1)]
            avg_gap = sum(gaps) / len(gaps) if gaps else 0
            
            for i, gap in enumerate(gaps):
                if gap > threshold * avg_gap and avg_gap > 0:
                    voids.append({
                        "side": "bid",
                        "price_from": bids[i+1][0],
                        "price_to": bids[i][0],
                        "gap": gap,
                        "severity": gap / avg_gap
                    })
        
        # Check asks for voids (ascending prices)
        asks = depth["asks"]
        if len(asks) >= 3:
            gaps = [asks[i+1][0] - asks[i][0] for i in range(len(asks)-1)]
            avg_gap = sum(gaps) / len(gaps) if gaps else 0
            
            for i, gap in enumerate(gaps):
                if gap > threshold * avg_gap and avg_gap > 0:
                    voids.append({
                        "side": "ask",
                        "price_from": asks[i][0],
                        "price_to": asks[i+1][0],
                        "gap": gap,
                        "severity": gap / avg_gap
                    })
        
        return voids
    
    def get_total_liquidity(self, symbol: str, levels: int = 10) -> Optional[Dict]:
        """
        Get total liquidity in order book.
        
        Returns:
            {"bid_liquidity": X, "ask_liquidity": Y, "total": Z} or None
        """
        depth = self.get_latest_depth(symbol)
        if not depth:
            return None
        
        bids = depth["bids"][:levels]
        asks = depth["asks"][:levels]
        
        bid_liquidity = sum(price * qty for price, qty in bids)
        ask_liquidity = sum(price * qty for price, qty in asks)
        
        return {
            "bid_liquidity": bid_liquidity,
            "ask_liquidity": ask_liquidity,
            "total": bid_liquidity + ask_liquidity,
            "imbalance": bid_liquidity / ask_liquidity if ask_liquidity > 0 else None
        }
    
    def get_best_bid_ask(self, symbol: str) -> Optional[Dict]:
        """Get best bid and ask prices with spread"""
        depth = self.get_latest_depth(symbol)
        if not depth or not depth["bids"] or not depth["asks"]:
            return None
        
        best_bid = depth["bids"][0][0]
        best_ask = depth["asks"][0][0]
        spread = best_ask - best_bid
        spread_pct = (spread / best_bid) * 100 if best_bid > 0 else 0
        
        return {
            "bid": best_bid,
            "ask": best_ask,
            "spread": spread,
            "spread_pct": spread_pct
        }

