"""
Confluence Calculator - Calculate multi-timeframe confluence scores
"""
import logging
from typing import Dict, List
from datetime import datetime

logger = logging.getLogger(__name__)


class ConfluenceCalculator:
    """Calculate confluence scores across multiple timeframes"""
    
    def __init__(self, indicator_bridge):
        self.indicator_bridge = indicator_bridge
    
    def calculate_confluence(self, symbol: str) -> Dict:
        """
        Calculate confluence score for a symbol across all timeframes
        
        Returns:
            dict with score (0-100), grade (A/B/C/D/F), and factor breakdown
        """
        try:
            # Get multi-timeframe data
            multi_data = self.indicator_bridge.get_multi(symbol)
            
            if not multi_data:
                logger.warning(f"No data available for {symbol}")
                return self._empty_result()
            
            # Calculate individual factors
            trend_score = self._calculate_trend_alignment(multi_data)
            momentum_score = self._calculate_momentum_alignment(multi_data)
            support_resistance_score = self._calculate_sr_confluence(multi_data)
            volume_score = self._calculate_volume_confirmation(multi_data)
            volatility_score = self._calculate_volatility_health(multi_data)
            
            # Weighted average
            weights = {
                "trend": 0.30,
                "momentum": 0.25,
                "support_resistance": 0.25,
                "volume": 0.10,
                "volatility": 0.10
            }
            
            total_score = (
                trend_score * weights["trend"] +
                momentum_score * weights["momentum"] +
                support_resistance_score * weights["support_resistance"] +
                volume_score * weights["volume"] +
                volatility_score * weights["volatility"]
            )
            
            # Determine grade
            grade = self._score_to_grade(total_score)
            
            # Determine recommendation
            recommendation = self._get_recommendation(total_score, grade)
            
            return {
                "symbol": symbol,
                "confluence_score": round(total_score, 2),
                "grade": grade,
                "recommendation": recommendation,
                "factors": {
                    "trend_alignment": round(trend_score, 2),
                    "momentum_alignment": round(momentum_score, 2),
                    "support_resistance": round(support_resistance_score, 2),
                    "volume_confirmation": round(volume_score, 2),
                    "volatility_health": round(volatility_score, 2)
                },
                "weights": weights,
                "timestamp": datetime.utcnow().isoformat()
            }
            
        except Exception as e:
            logger.error(f"Error calculating confluence for {symbol}: {e}", exc_info=True)
            return self._empty_result()
    
    def _calculate_trend_alignment(self, multi_data: Dict) -> float:
        """
        Calculate trend alignment score (0-100)
        Checks if EMAs are aligned across timeframes
        """
        timeframes = ["M5", "M15", "M30", "H1", "H4"]
        scores = []
        
        for tf in timeframes:
            tf_data = multi_data.get(tf, {})
            if not tf_data:
                continue
            
            ema20 = float(tf_data.get("ema20", 0))
            ema50 = float(tf_data.get("ema50", 0))
            ema200 = float(tf_data.get("ema200", 0))
            
            # Get current close
            close_data = tf_data.get("close", 0)
            if isinstance(close_data, list):
                close = float(close_data[-1]) if close_data else 0.0
            else:
                close = float(close_data) if close_data else 0.0
            close = float(tf_data.get("current_close", close))
            
            if ema20 == 0 or ema50 == 0 or ema200 == 0 or close == 0:
                continue
            
            # Check alignment
            tf_score = 0
            
            # Bullish alignment: Price > EMA20 > EMA50 > EMA200
            if close > ema20 > ema50 > ema200:
                tf_score = 100
            # Bearish alignment: Price < EMA20 < EMA50 < EMA200
            elif close < ema20 < ema50 < ema200:
                tf_score = 100
            # Partial alignment
            elif (close > ema20 > ema50) or (close < ema20 < ema50):
                tf_score = 70
            elif (close > ema20) or (close < ema20):
                tf_score = 40
            else:
                tf_score = 0
            
            scores.append(tf_score)
        
        return sum(scores) / len(scores) if scores else 0
    
    def _calculate_momentum_alignment(self, multi_data: Dict) -> float:
        """
        Calculate momentum alignment score (0-100)
        Checks if RSI and MACD align across timeframes
        """
        timeframes = ["M5", "M15", "M30", "H1", "H4"]
        scores = []
        
        for tf in timeframes:
            tf_data = multi_data.get(tf, {})
            if not tf_data:
                continue
            
            rsi = float(tf_data.get("rsi", 50))
            macd = float(tf_data.get("macd", 0))
            macd_signal = float(tf_data.get("macd_signal", 0))
            
            tf_score = 0
            
            # Strong bullish momentum
            if rsi > 60 and macd > macd_signal and macd > 0:
                tf_score = 100
            # Strong bearish momentum
            elif rsi < 40 and macd < macd_signal and macd < 0:
                tf_score = 100
            # Moderate bullish
            elif rsi > 50 and macd > macd_signal:
                tf_score = 70
            # Moderate bearish
            elif rsi < 50 and macd < macd_signal:
                tf_score = 70
            # Neutral
            elif 45 <= rsi <= 55:
                tf_score = 50
            else:
                tf_score = 30
            
            scores.append(tf_score)
        
        return sum(scores) / len(scores) if scores else 50
    
    def _calculate_sr_confluence(self, multi_data: Dict) -> float:
        """
        Calculate support/resistance confluence score (0-100)
        Checks if price is near key levels across timeframes
        """
        timeframes = ["M5", "M15", "M30", "H1", "H4"]
        scores = []
        
        for tf in timeframes:
            tf_data = multi_data.get(tf, {})
            if not tf_data:
                continue
            
            # Get current close
            close_data = tf_data.get("close", 0)
            if isinstance(close_data, list):
                close = float(close_data[-1]) if close_data else 0.0
            else:
                close = float(close_data) if close_data else 0.0
            close = float(tf_data.get("current_close", close))
            
            ema20 = float(tf_data.get("ema20", 0))
            ema50 = float(tf_data.get("ema50", 0))
            ema200 = float(tf_data.get("ema200", 0))
            
            bb_upper = float(tf_data.get("bb_upper", 0))
            bb_lower = float(tf_data.get("bb_lower", 0))
            
            if close == 0:
                continue
            
            tf_score = 50  # Default neutral
            
            # Check if price is near key levels (within 0.5%)
            tolerance = close * 0.005
            
            near_ema20 = abs(close - ema20) < tolerance if ema20 > 0 else False
            near_ema50 = abs(close - ema50) < tolerance if ema50 > 0 else False
            near_ema200 = abs(close - ema200) < tolerance if ema200 > 0 else False
            near_bb_upper = abs(close - bb_upper) < tolerance if bb_upper > 0 else False
            near_bb_lower = abs(close - bb_lower) < tolerance if bb_lower > 0 else False
            
            # Score based on proximity to key levels
            if near_ema200:
                tf_score = 100  # EMA200 is most significant
            elif near_ema50:
                tf_score = 85
            elif near_ema20:
                tf_score = 70
            elif near_bb_upper or near_bb_lower:
                tf_score = 75
            else:
                tf_score = 50
            
            scores.append(tf_score)
        
        return sum(scores) / len(scores) if scores else 50
    
    def _calculate_volume_confirmation(self, multi_data: Dict) -> float:
        """
        Calculate volume confirmation score (0-100)
        Checks if volume supports the move
        """
        # For now, return neutral score as volume data may not be available
        # This can be enhanced when volume data is integrated
        return 60
    
    def _calculate_volatility_health(self, multi_data: Dict) -> float:
        """
        Calculate volatility health score (0-100)
        Checks if volatility is in healthy range (not too high, not too low)
        """
        timeframes = ["M15", "M30", "H1"]
        scores = []
        
        for tf in timeframes:
            tf_data = multi_data.get(tf, {})
            if not tf_data:
                continue
            
            atr = float(tf_data.get("atr14", 0))
            
            # Get current close for percentage calculation
            close_data = tf_data.get("close", 0)
            if isinstance(close_data, list):
                close = float(close_data[-1]) if close_data else 0.0
            else:
                close = float(close_data) if close_data else 0.0
            close = float(tf_data.get("current_close", close))
            
            if atr == 0 or close == 0:
                continue
            
            # Calculate ATR as percentage of price
            atr_pct = (atr / close) * 100
            
            # Optimal ATR range: 0.5% - 2.0%
            if 0.5 <= atr_pct <= 2.0:
                tf_score = 100
            elif 0.3 <= atr_pct < 0.5:
                tf_score = 70  # Too low (choppy)
            elif 2.0 < atr_pct <= 3.0:
                tf_score = 70  # Slightly high
            elif atr_pct > 3.0:
                tf_score = 40  # Too high (risky)
            else:
                tf_score = 50
            
            scores.append(tf_score)
        
        return sum(scores) / len(scores) if scores else 60
    
    def _score_to_grade(self, score: float) -> str:
        """Convert score to letter grade"""
        if score >= 85:
            return "A"
        elif score >= 70:
            return "B"
        elif score >= 55:
            return "C"
        elif score >= 40:
            return "D"
        else:
            return "F"
    
    def _get_recommendation(self, score: float, grade: str) -> str:
        """Get recommendation based on score"""
        if grade == "A":
            return "Excellent setup - High confidence recommended"
        elif grade == "B":
            return "Good setup - Moderate to high confidence"
        elif grade == "C":
            return "Fair setup - Moderate confidence, manage risk carefully"
        elif grade == "D":
            return "Weak setup - Low confidence, consider skipping"
        else:
            return "Poor setup - Not recommended"
    
    def _empty_result(self) -> Dict:
        """Return empty result when data is unavailable"""
        return {
            "symbol": "",
            "confluence_score": 0,
            "grade": "F",
            "recommendation": "No data available",
            "factors": {
                "trend_alignment": 0,
                "momentum_alignment": 0,
                "support_resistance": 0,
                "volume_confirmation": 0,
                "volatility_health": 0
            },
            "weights": {},
            "timestamp": datetime.utcnow().isoformat()
        }
    
    def get_confluence_for_multiple(self, symbols: List[str]) -> Dict[str, Dict]:
        """Get confluence scores for multiple symbols"""
        results = {}
        for symbol in symbols:
            results[symbol] = self.calculate_confluence(symbol)
        return results
