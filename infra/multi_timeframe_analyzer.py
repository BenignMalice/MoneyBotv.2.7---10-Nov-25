"""
Multi-Timeframe Analyzer - Proper top-down analysis across 5 timeframes
Enhanced with Advanced institutional-grade indicators
"""
import logging
from typing import Dict, Optional
from datetime import datetime

logger = logging.getLogger(__name__)


class MultiTimeframeAnalyzer:
    """
    Analyze symbol across M5, M15, M30, H1, H4 using proper top-down methodology
    Enhanced with V8 Advanced Technical Features
    
    Hierarchy:
    H4 = Macro Tide (overall bias)
    H1 = Swing Context (structure zones)
    M30 = Setup Frame (structure breaks)
    M15 = Trigger Frame (entry signals)
    M5 = Execution Frame (precise entry/exit)
    
    V8 Enhancement:
    - Integrates RMAG, EMA Slope, Bollinger-ADX, Pressure Ratio, MTF Alignment
    - Uses Advanced features for confidence adjustments
    - Provides institutional-grade market structure analysis
    """
    
    def __init__(self, indicator_bridge, mt5_service=None):
        self.indicator_bridge = indicator_bridge
        self.mt5_service = mt5_service
        self.advanced_features = None
    
    def analyze(self, symbol: str) -> Dict:
        """
        Perform complete multi-timeframe analysis with V8 enhancement
        
        Returns comprehensive analysis with:
        - H4 bias (trend direction)
        - H1 momentum (continuation/pullback)
        - M30 setup (structure confirmation)
        - M15 trigger (entry signal)
        - M5 execution (precise timing)
        - Overall confluence score
        - Trade recommendation
        - V8 advanced indicators and insights
        """
        try:
            # Get all timeframe data
            multi_data = self.indicator_bridge.get_multi(symbol)
            
            if not multi_data:
                return self._empty_result(symbol)
            
            # Fetch Advanced features for advanced analysis
            self.advanced_features = self._fetch_advanced_features(symbol)
            
            # Analyze each timeframe (now Advanced-enhanced)
            h4_analysis = self._analyze_h4_bias(multi_data.get("H4", {}))
            h1_analysis = self._analyze_h1_context(multi_data.get("H1", {}), h4_analysis)
            m30_analysis = self._analyze_m30_setup(multi_data.get("M30", {}), h1_analysis)
            m15_analysis = self._analyze_m15_trigger(multi_data.get("M15", {}), m30_analysis)
            m5_analysis = self._analyze_m5_execution(multi_data.get("M5", {}), m15_analysis)
            
            # Calculate alignment score (Advanced-enhanced)
            alignment_score = self._calculate_alignment(
                h4_analysis, h1_analysis, m30_analysis, m15_analysis, m5_analysis
            )
            
            # Generate recommendation (Advanced-enhanced)
            recommendation = self._generate_recommendation(
                h4_analysis, h1_analysis, m30_analysis, m15_analysis, m5_analysis, alignment_score
            )
            
            # Build result with Advanced insights
            result = {
                "symbol": symbol,
                "timestamp": datetime.utcnow().isoformat(),
                "timeframes": {
                    "H4": h4_analysis,
                    "H1": h1_analysis,
                    "M30": m30_analysis,
                    "M15": m15_analysis,
                    "M5": m5_analysis
                },
                "alignment_score": alignment_score,
                "recommendation": recommendation
            }
            
            # Add Advanced insights if available
            if self.advanced_features:
                result["advanced_insights"] = self._generate_advanced_insights()
                result["advanced_summary"] = self._generate_advanced_summary()
            
            return result
            
        except Exception as e:
            logger.error(f"Multi-timeframe analysis error for {symbol}: {e}", exc_info=True)
            return self._empty_result(symbol)
    
    def _analyze_h4_bias(self, h4_data: Dict) -> Dict:
        """
        H4 = Macro Tide
        Determines overall trend bias and direction
        """
        if not h4_data:
            return {"bias": "UNKNOWN", "confidence": 0, "reason": "No H4 data"}
        
        ema20 = float(h4_data.get("ema20", 0))
        ema50 = float(h4_data.get("ema50", 0))
        ema200 = float(h4_data.get("ema200", 0))
        adx = float(h4_data.get("adx", 0))
        rsi = float(h4_data.get("rsi", 50))
        
        # Get current close
        close_data = h4_data.get("close", 0)
        if isinstance(close_data, list):
            close = float(close_data[-1]) if close_data else 0.0
        else:
            close = float(close_data) if close_data else 0.0
        close = float(h4_data.get("current_close", close))
        
        # Determine bias
        bias = "NEUTRAL"
        confidence = 50
        reason = ""
        
        if close > ema20 > ema50 > ema200:
            bias = "BULLISH"
            confidence = 85 if adx > 25 else 70
            reason = "Strong bullish alignment: Price > EMA20 > EMA50 > EMA200"
            if adx > 25:
                reason += f" | Strong trend (ADX={adx:.1f})"
        elif close < ema20 < ema50 < ema200:
            bias = "BEARISH"
            confidence = 85 if adx > 25 else 70
            reason = "Strong bearish alignment: Price < EMA20 < EMA50 < EMA200"
            if adx > 25:
                reason += f" | Strong trend (ADX={adx:.1f})"
        elif close > ema20 > ema50:
            bias = "BULLISH"
            confidence = 65
            reason = "Moderate bullish: Price > EMA20 > EMA50"
        elif close < ema20 < ema50:
            bias = "BEARISH"
            confidence = 65
            reason = "Moderate bearish: Price < EMA20 < EMA50"
        else:
            bias = "NEUTRAL"
            confidence = 40
            reason = "No clear EMA alignment - choppy or transitioning"
        
        return {
            "bias": bias,
            "confidence": confidence,
            "reason": reason,
            "adx": adx,
            "rsi": rsi,
            "ema_stack": f"EMA20={ema20:.2f}, EMA50={ema50:.2f}, EMA200={ema200:.2f}",
            "verdict": f"H4 Bias: {bias} ({confidence}% confidence)"
        }
    
    def _analyze_h1_context(self, h1_data: Dict, h4_analysis: Dict) -> Dict:
        """
        H1 = Swing Context
        Confirms momentum and identifies structure zones
        """
        if not h1_data:
            return {"status": "UNKNOWN", "confidence": 0, "reason": "No H1 data"}
        
        ema20 = float(h1_data.get("ema20", 0))
        ema50 = float(h1_data.get("ema50", 0))
        rsi = float(h1_data.get("rsi", 50))
        macd = float(h1_data.get("macd", 0))
        macd_signal = float(h1_data.get("macd_signal", 0))
        
        close_data = h1_data.get("close", 0)
        if isinstance(close_data, list):
            close = float(close_data[-1]) if close_data else 0.0
        else:
            close = float(close_data) if close_data else 0.0
        close = float(h1_data.get("current_close", close))
        
        h4_bias = h4_analysis.get("bias", "NEUTRAL")
        
        # Determine H1 status
        status = "NEUTRAL"
        confidence = 50
        reason = ""
        
        # Check if H1 aligns with H4
        if h4_bias == "BULLISH":
            if close > ema20 and rsi > 50:
                status = "CONTINUATION"
                confidence = 80
                reason = "H1 confirms H4 bullish bias - price above EMA20, RSI > 50"
            elif close < ema20 and 40 <= rsi <= 60:
                status = "PULLBACK"
                confidence = 75
                reason = "Healthy pullback in H4 uptrend - potential buy opportunity"
            else:
                status = "DIVERGENCE"
                confidence = 40
                reason = "H1 not aligned with H4 bullish bias - caution"
        
        elif h4_bias == "BEARISH":
            if close < ema20 and rsi < 50:
                status = "CONTINUATION"
                confidence = 80
                reason = "H1 confirms H4 bearish bias - price below EMA20, RSI < 50"
            elif close > ema20 and 40 <= rsi <= 60:
                status = "PULLBACK"
                confidence = 75
                reason = "Healthy pullback in H4 downtrend - potential sell opportunity"
            else:
                status = "DIVERGENCE"
                confidence = 40
                reason = "H1 not aligned with H4 bearish bias - caution"
        
        else:
            status = "RANGING"
            confidence = 50
            reason = "H4 neutral - H1 showing range-bound behavior"
        
        return {
            "status": status,
            "confidence": confidence,
            "reason": reason,
            "rsi": rsi,
            "macd_cross": "bullish" if macd > macd_signal else "bearish",
            "price_vs_ema20": "above" if close > ema20 else "below",
            "verdict": f"H1 Context: {status} ({confidence}% confidence)"
        }
    
    def _analyze_m30_setup(self, m30_data: Dict, h1_analysis: Dict) -> Dict:
        """
        M30 = Setup Frame
        Validates structure breaks and pattern formation
        """
        if not m30_data:
            return {"setup": "NONE", "confidence": 0, "reason": "No M30 data"}
        
        rsi = float(m30_data.get("rsi", 50))
        ema20 = float(m30_data.get("ema20", 0))
        ema50 = float(m30_data.get("ema50", 0))
        atr = float(m30_data.get("atr14", 0))
        
        close_data = m30_data.get("close", 0)
        if isinstance(close_data, list):
            close = float(close_data[-1]) if close_data else 0.0
        else:
            close = float(close_data) if close_data else 0.0
        close = float(m30_data.get("current_close", close))
        
        h1_status = h1_analysis.get("status", "NEUTRAL")
        
        # Determine M30 setup
        setup = "NONE"
        confidence = 50
        reason = ""
        
        if h1_status == "CONTINUATION":
            if close > ema20 > ema50 and rsi > 55:
                setup = "BUY_SETUP"
                confidence = 80
                reason = "M30 confirms continuation - bullish structure intact"
            elif close < ema20 < ema50 and rsi < 45:
                setup = "SELL_SETUP"
                confidence = 80
                reason = "M30 confirms continuation - bearish structure intact"
        
        elif h1_status == "PULLBACK":
            if close > ema50 and 40 <= rsi <= 50:
                setup = "BUY_SETUP"
                confidence = 75
                reason = "M30 shows pullback ending - RSI near support, price above EMA50"
            elif close < ema50 and 50 <= rsi <= 60:
                setup = "SELL_SETUP"
                confidence = 75
                reason = "M30 shows pullback ending - RSI near resistance, price below EMA50"
        
        else:
            setup = "WAIT"
            confidence = 30
            reason = "M30 structure unclear - wait for better setup"
        
        return {
            "setup": setup,
            "confidence": confidence,
            "reason": reason,
            "rsi": rsi,
            "atr": atr,
            "ema_alignment": "bullish" if ema20 > ema50 else "bearish" if ema20 < ema50 else "neutral",
            "verdict": f"M30 Setup: {setup} ({confidence}% confidence)"
        }
    
    def _analyze_m15_trigger(self, m15_data: Dict, m30_analysis: Dict) -> Dict:
        """
        M15 = Trigger Frame
        Generates entry signals and confirms patterns
        """
        if not m15_data:
            return {"trigger": "NONE", "confidence": 0, "reason": "No M15 data"}
        
        rsi = float(m15_data.get("rsi", 50))
        macd = float(m15_data.get("macd", 0))
        macd_signal = float(m15_data.get("macd_signal", 0))
        ema20 = float(m15_data.get("ema20", 0))
        
        close_data = m15_data.get("close", 0)
        if isinstance(close_data, list):
            close = float(close_data[-1]) if close_data else 0.0
        else:
            close = float(close_data) if close_data else 0.0
        close = float(m15_data.get("current_close", close))
        
        m30_setup = m30_analysis.get("setup", "NONE")
        
        # Determine M15 trigger
        trigger = "NONE"
        confidence = 50
        reason = ""
        
        if m30_setup == "BUY_SETUP":
            if close > ema20 and macd > macd_signal and rsi > 50:
                trigger = "BUY_TRIGGER"
                confidence = 85
                reason = "M15 buy trigger: Price > EMA20, MACD bullish cross, RSI > 50"
            elif close > ema20 and rsi > 45:
                trigger = "BUY_WATCH"
                confidence = 65
                reason = "M15 potential buy - waiting for MACD confirmation"
        
        elif m30_setup == "SELL_SETUP":
            if close < ema20 and macd < macd_signal and rsi < 50:
                trigger = "SELL_TRIGGER"
                confidence = 85
                reason = "M15 sell trigger: Price < EMA20, MACD bearish cross, RSI < 50"
            elif close < ema20 and rsi < 55:
                trigger = "SELL_WATCH"
                confidence = 65
                reason = "M15 potential sell - waiting for MACD confirmation"
        
        else:
            trigger = "WAIT"
            confidence = 30
            reason = "M15 no trigger - M30 setup not ready"
        
        return {
            "trigger": trigger,
            "confidence": confidence,
            "reason": reason,
            "rsi": rsi,
            "macd_status": "bullish" if macd > macd_signal else "bearish",
            "price_vs_ema20": "above" if close > ema20 else "below",
            "verdict": f"M15 Trigger: {trigger} ({confidence}% confidence)"
        }
    
    def _analyze_m5_execution(self, m5_data: Dict, m15_analysis: Dict) -> Dict:
        """
        M5 = Execution Frame
        Provides precise entry timing and stop placement
        """
        if not m5_data:
            return {"execution": "NONE", "confidence": 0, "reason": "No M5 data"}
        
        atr = float(m5_data.get("atr14", 0))
        ema20 = float(m5_data.get("ema20", 0))
        
        close_data = m5_data.get("close", 0)
        if isinstance(close_data, list):
            close = float(close_data[-1]) if close_data else 0.0
        else:
            close = float(close_data) if close_data else 0.0
        close = float(m5_data.get("current_close", close))
        
        m15_trigger = m15_analysis.get("trigger", "NONE")
        
        # Determine M5 execution
        execution = "NONE"
        confidence = 50
        reason = ""
        entry_suggestion = None
        stop_suggestion = None
        
        if m15_trigger == "BUY_TRIGGER":
            execution = "BUY_NOW"
            confidence = 85
            entry_suggestion = close
            stop_suggestion = close - (atr * 1.5)
            reason = f"M5 ready for buy execution - Entry: {close:.2f}, SL: {stop_suggestion:.2f}"
        
        elif m15_trigger == "SELL_TRIGGER":
            execution = "SELL_NOW"
            confidence = 85
            entry_suggestion = close
            stop_suggestion = close + (atr * 1.5)
            reason = f"M5 ready for sell execution - Entry: {close:.2f}, SL: {stop_suggestion:.2f}"
        
        elif m15_trigger in ["BUY_WATCH", "SELL_WATCH"]:
            execution = "WAIT_FOR_M15"
            confidence = 60
            reason = "M5 ready but waiting for M15 confirmation"
        
        else:
            execution = "NO_TRADE"
            confidence = 30
            reason = "M5 no execution - higher timeframes not aligned"
        
        return {
            "execution": execution,
            "confidence": confidence,
            "reason": reason,
            "entry_price": entry_suggestion,
            "stop_loss": stop_suggestion,
            "atr": atr,
            "verdict": f"M5 Execution: {execution} ({confidence}% confidence)"
        }
    
    def _calculate_alignment(self, h4, h1, m30, m15, m5) -> int:
        """
        Calculate overall timeframe alignment score (0-100)
        Enhanced with V8 confidence adjustments
        """
        # Base alignment score from traditional analysis
        scores = [
            h4.get("confidence", 0) * 0.30,  # H4 most important
            h1.get("confidence", 0) * 0.25,  # H1 second
            m30.get("confidence", 0) * 0.20,  # M30 third
            m15.get("confidence", 0) * 0.15,  # M15 fourth
            m5.get("confidence", 0) * 0.10   # M5 least weight
        ]
        base_score = sum(scores)
        
        # Apply Advanced confidence adjustments if available
        if self.advanced_features:
            insights = self._generate_advanced_insights()
            
            # Aggregate Advanced confidence adjustments
            advanced_adjustment = 0
            advanced_adjustment += insights.get("rmag_analysis", {}).get("confidence_adjustment", 0)
            advanced_adjustment += insights.get("ema_slope_quality", {}).get("confidence_adjustment", 0)
            advanced_adjustment += insights.get("volatility_state", {}).get("confidence_adjustment", 0)
            advanced_adjustment += insights.get("momentum_quality", {}).get("confidence_adjustment", 0)
            advanced_adjustment += insights.get("mtf_alignment", {}).get("confidence_adjustment", 0)
            
            # Apply Advanced adjustment (capped at ±20 points)
            advanced_adjustment = max(-20, min(20, advanced_adjustment))
            
            logger.info(f"Advanced confidence adjustment: {advanced_adjustment:+d} points")
            
            final_score = base_score + advanced_adjustment
            return int(max(0, min(100, final_score)))  # Clamp to 0-100
        
        return int(base_score)
    
    def _generate_recommendation(self, h4, h1, m30, m15, m5, alignment_score) -> Dict:
        """Generate final trade recommendation with Advanced enhancement"""
        
        h4_bias = h4.get("bias", "NEUTRAL")
        m15_trigger = m15.get("trigger", "NONE")
        m5_execution = m5.get("execution", "NONE")
        
        # Determine action
        if alignment_score >= 75 and m5_execution in ["BUY_NOW", "SELL_NOW"]:
            action = m5_execution.replace("_NOW", "")
            confidence = alignment_score
            reason = f"Strong multi-timeframe alignment ({alignment_score}/100)"
        elif alignment_score >= 60 and m15_trigger in ["BUY_TRIGGER", "SELL_TRIGGER"]:
            action = m15_trigger.replace("_TRIGGER", "")
            confidence = alignment_score
            reason = f"Good multi-timeframe alignment ({alignment_score}/100)"
        else:
            action = "WAIT"
            confidence = alignment_score
            reason = f"Weak alignment ({alignment_score}/100) - wait for better setup"
        
        # Add Advanced context to reason if available
        if self.advanced_features:
            advanced_summary = self._generate_advanced_summary()
            if advanced_summary and advanced_summary != "Advanced Analysis: Normal market conditions":
                reason += f" | {advanced_summary}"
        
        return {
            "action": action,
            "confidence": confidence,
            "reason": reason,
            "h4_bias": h4_bias,
            "entry_price": m5.get("entry_price"),
            "stop_loss": m5.get("stop_loss"),
            "summary": (
                f"H4: {h4_bias} | "
                f"H1: {h1.get('status', 'UNKNOWN')} | "
                f"M30: {m30.get('setup', 'NONE')} | "
                f"M15: {m15_trigger} | "
                f"M5: {m5_execution}"
            )
        }
    
    def _empty_result(self, symbol: str) -> Dict:
        """Return empty result when data unavailable"""
        return {
            "symbol": symbol,
            "timestamp": datetime.utcnow().isoformat(),
            "timeframes": {},
            "alignment_score": 0,
            "recommendation": {
                "action": "WAIT",
                "confidence": 0,
                "reason": "No data available",
                "summary": "Unable to analyze - no market data"
            }
        }
    
    def _fetch_advanced_features(self, symbol: str) -> Optional[Dict]:
        """Fetch Advanced technical features"""
        try:
            from infra.feature_builder_advanced import build_features_advanced
            
            if not self.mt5_service or not self.indicator_bridge:
                logger.debug("Advanced features unavailable: MT5 service or indicator bridge not initialized")
                return None
            
            v8_data = build_features_advanced(
                symbol=symbol,
                mt5svc=self.mt5_service,
                bridge=self.indicator_bridge,
                timeframes=["M5", "M15", "H1"]
            )
            
            if v8_data and "features" in v8_data:
                logger.info(f"✅ Advanced features loaded for multi-timeframe analysis: {symbol}")
                return v8_data.get("features", {})
            
            return None
            
        except Exception as e:
            logger.debug(f"Advanced features not available: {e}")
            return None
    
    def _generate_advanced_insights(self) -> Dict:
        """Generate structured Advanced insights from features"""
        if not self.advanced_features:
            return {}
        
        insights = {
            "rmag_analysis": self._analyze_rmag(),
            "ema_slope_quality": self._analyze_ema_slope(),
            "volatility_state": self._analyze_volatility_state(),
            "momentum_quality": self._analyze_momentum_quality(),
            "mtf_alignment": self._analyze_mtf_alignment(),
            "market_structure": self._analyze_market_structure_advanced()
        }
        
        return insights
    
    def _analyze_rmag(self) -> Dict:
        """Analyze RMAG (Relative Moving Average Gap)"""
        if not self.advanced_features:
            return {}
        
        m5_rmag = self.advanced_features.get("M5", {}).get("rmag", {})
        ema200_atr = m5_rmag.get("ema200_atr", 0)
        vwap_atr = m5_rmag.get("vwap_atr", 0)
        
        if abs(ema200_atr) > 2.0:
            status = "STRETCHED"
            interpretation = f"Price is {abs(ema200_atr):.1f}σ from EMA200 - expect mean reversion"
            confidence_adjustment = -15
        elif abs(ema200_atr) > 1.5:
            status = "EXTENDED"
            interpretation = f"Price moderately stretched ({abs(ema200_atr):.1f}σ) - caution on new entries"
            confidence_adjustment = -5
        else:
            status = "NORMAL"
            interpretation = f"Price within normal range ({abs(ema200_atr):.1f}σ) - safe to trade"
            confidence_adjustment = 0
        
        return {
            "status": status,
            "ema200_stretch": ema200_atr,
            "vwap_stretch": vwap_atr,
            "interpretation": interpretation,
            "confidence_adjustment": confidence_adjustment
        }
    
    def _analyze_ema_slope(self) -> Dict:
        """Analyze EMA Slope Strength"""
        if not self.advanced_features:
            return {}
        
        m15_slope = self.advanced_features.get("M15", {}).get("ema_slope", {})
        ema50 = m15_slope.get("ema50", 0)
        ema200 = m15_slope.get("ema200", 0)
        
        if ema50 > 0.15 and ema200 > 0.05:
            quality = "QUALITY_UPTREND"
            interpretation = "Strong uptrend with quality EMA slopes"
            confidence_adjustment = +10
        elif ema50 < -0.15 and ema200 < -0.05:
            quality = "QUALITY_DOWNTREND"
            interpretation = "Strong downtrend with quality EMA slopes"
            confidence_adjustment = +10
        elif abs(ema50) < 0.05 and abs(ema200) < 0.03:
            quality = "FLAT"
            interpretation = "Flat EMAs - avoid trend trades"
            confidence_adjustment = -10
        else:
            quality = "MODERATE"
            interpretation = "Moderate trend - proceed with caution"
            confidence_adjustment = 0
        
        return {
            "quality": quality,
            "ema50_slope": ema50,
            "ema200_slope": ema200,
            "interpretation": interpretation,
            "confidence_adjustment": confidence_adjustment
        }
    
    def _analyze_volatility_state(self) -> Dict:
        """Analyze Bollinger-ADX Fusion (Volatility State)"""
        if not self.advanced_features:
            return {}
        
        m15_vol = self.advanced_features.get("M15", {}).get("vol_trend", {})
        state = m15_vol.get("state", "unknown")
        bb_width = m15_vol.get("bb_width", 0)
        adx = m15_vol.get("adx", 0)
        
        interpretations = {
            "squeeze_no_trend": {
                "action": "WAIT",
                "interpretation": "Low volatility squeeze - anticipate breakout, wait for momentum",
                "confidence_adjustment": -10
            },
            "squeeze_with_trend": {
                "action": "CAUTION",
                "interpretation": "Choppy consolidation within trend - proceed with caution",
                "confidence_adjustment": -5
            },
            "expansion_strong_trend": {
                "action": "RIDE",
                "interpretation": "High volatility with strong trend - momentum continuation likely",
                "confidence_adjustment": +10
            },
            "expansion_weak_trend": {
                "action": "AVOID",
                "interpretation": "Volatile but directionless - range trading only",
                "confidence_adjustment": -10
            }
        }
        
        state_info = interpretations.get(state, {
            "action": "NEUTRAL",
            "interpretation": "Unknown volatility state",
            "confidence_adjustment": 0
        })
        
        return {
            "state": state,
            "bb_width": bb_width,
            "adx": adx,
            "action": state_info["action"],
            "interpretation": state_info["interpretation"],
            "confidence_adjustment": state_info["confidence_adjustment"]
        }
    
    def _analyze_momentum_quality(self) -> Dict:
        """Analyze RSI-ADX Pressure Ratio (Momentum Quality)"""
        if not self.advanced_features:
            return {}
        
        m15_pressure = self.advanced_features.get("M15", {}).get("pressure", {})
        ratio = m15_pressure.get("ratio", 0)
        rsi = m15_pressure.get("rsi", 50)
        adx = m15_pressure.get("adx", 0)
        
        if rsi > 60 and adx < 20 and ratio > 3.0:
            quality = "FAKE_MOMENTUM"
            interpretation = f"High RSI ({rsi:.0f}) but weak ADX ({adx:.0f}) - fake momentum, fade risk"
            confidence_adjustment = -10
        elif rsi > 60 and adx > 30:
            quality = "QUALITY_MOMENTUM"
            interpretation = f"High RSI ({rsi:.0f}) with strong ADX ({adx:.0f}) - quality trend momentum"
            confidence_adjustment = +10
        elif rsi < 40 and adx < 20:
            quality = "FAKE_WEAKNESS"
            interpretation = f"Low RSI ({rsi:.0f}) but weak ADX ({adx:.0f}) - fake weakness, bounce risk"
            confidence_adjustment = -10
        else:
            quality = "NORMAL"
            interpretation = "Normal momentum conditions"
            confidence_adjustment = 0
        
        return {
            "quality": quality,
            "ratio": ratio,
            "rsi": rsi,
            "adx": adx,
            "interpretation": interpretation,
            "confidence_adjustment": confidence_adjustment
        }
    
    def _analyze_mtf_alignment(self) -> Dict:
        """Analyze Multi-Timeframe Alignment Score"""
        if not self.advanced_features:
            return {}
        
        mtf_score = self.advanced_features.get("mtf_score", {})
        total = mtf_score.get("total", 0)
        m5 = mtf_score.get("m5", 0)
        m15 = mtf_score.get("m15", 0)
        h1 = mtf_score.get("h1", 0)
        max_score = mtf_score.get("max", 3)
        
        if total >= 2:
            status = "STRONG_ALIGNMENT"
            interpretation = f"Strong confluence ({total}/{max_score} timeframes aligned)"
            confidence_adjustment = +10
        elif total == 1:
            status = "WEAK_ALIGNMENT"
            interpretation = f"Weak confluence ({total}/{max_score} timeframe aligned) - mixed signals"
            confidence_adjustment = -5
        else:
            status = "NO_ALIGNMENT"
            interpretation = "No timeframe agreement - avoid trade"
            confidence_adjustment = -15
        
        return {
            "status": status,
            "total": total,
            "max": max_score,
            "m5_aligned": bool(m5),
            "m15_aligned": bool(m15),
            "h1_aligned": bool(h1),
            "interpretation": interpretation,
            "confidence_adjustment": confidence_adjustment
        }
    
    def _analyze_market_structure_advanced(self) -> Dict:
        """Analyze market structure using Advanced features"""
        if not self.advanced_features:
            return {}
        
        m5_features = self.advanced_features.get("M5", {})
        
        # Liquidity analysis
        liquidity = m5_features.get("liquidity", {})
        pdl_dist = liquidity.get("pdl_dist_atr", 999)
        pdh_dist = liquidity.get("pdh_dist_atr", 999)
        equal_highs = liquidity.get("equal_highs", False)
        equal_lows = liquidity.get("equal_lows", False)
        
        # FVG analysis
        fvg = m5_features.get("fvg")
        fvg_nearby = False
        fvg_info = None
        if fvg and isinstance(fvg, dict):
            dist_to_fill = fvg.get("dist_to_fill_atr", 999)
            if dist_to_fill < 1.0:
                fvg_nearby = True
                fvg_info = {
                    "type": fvg.get("type", "unknown"),
                    "distance": dist_to_fill,
                    "interpretation": f"{fvg.get('type', 'unknown').title()} FVG nearby ({dist_to_fill:.1f} ATR) - likely fill target"
                }
        
        # VWAP deviation
        vwap = m5_features.get("vwap", {})
        vwap_zone = vwap.get("zone", "inside")
        vwap_dev = vwap.get("dev_atr", 0)
        
        return {
            "liquidity_risk": pdl_dist < 0.5 or pdh_dist < 0.5 or equal_highs or equal_lows,
            "pdl_distance": pdl_dist,
            "pdh_distance": pdh_dist,
            "equal_highs": equal_highs,
            "equal_lows": equal_lows,
            "fvg_nearby": fvg_nearby,
            "fvg_info": fvg_info,
            "vwap_zone": vwap_zone,
            "vwap_deviation": vwap_dev,
            "mean_reversion_risk": vwap_zone == "outer"
        }
    
    def _generate_advanced_summary(self) -> str:
        """Generate human-readable Advanced summary"""
        if not self.advanced_features:
            return "Advanced features unavailable"
        
        insights = self._generate_advanced_insights()
        
        summary_parts = []
        
        # RMAG
        rmag = insights.get("rmag_analysis", {})
        if rmag.get("status") == "STRETCHED":
            summary_parts.append(f"⚠️ Price stretched ({rmag.get('ema200_stretch', 0):.1f}σ)")
        
        # EMA Slope
        ema_slope = insights.get("ema_slope_quality", {})
        if ema_slope.get("quality") in ["QUALITY_UPTREND", "QUALITY_DOWNTREND"]:
            summary_parts.append(f"✅ {ema_slope.get('quality').replace('_', ' ').title()}")
        elif ema_slope.get("quality") == "FLAT":
            summary_parts.append("⚠️ Flat market")
        
        # Volatility State
        vol_state = insights.get("volatility_state", {})
        if vol_state.get("state") == "squeeze_no_trend":
            summary_parts.append("⏳ Squeeze - wait for breakout")
        elif vol_state.get("state") == "expansion_strong_trend":
            summary_parts.append("✅ Strong trend expansion")
        
        # Momentum Quality
        momentum = insights.get("momentum_quality", {})
        if momentum.get("quality") == "FAKE_MOMENTUM":
            summary_parts.append("⚠️ Fake momentum (high RSI + weak ADX)")
        elif momentum.get("quality") == "QUALITY_MOMENTUM":
            summary_parts.append("✅ Quality momentum")
        
        # MTF Alignment
        mtf = insights.get("mtf_alignment", {})
        total = mtf.get("total", 0)
        if total >= 2:
            summary_parts.append(f"✅ MTF Aligned ({total}/3)")
        elif total == 0:
            summary_parts.append("⚠️ No MTF alignment")
        
        # Market Structure
        structure = insights.get("market_structure", {})
        if structure.get("liquidity_risk"):
            summary_parts.append("⚠️ Near liquidity zone")
        if structure.get("fvg_nearby"):
            fvg_info = structure.get("fvg_info", {})
            summary_parts.append(f"🎯 {fvg_info.get('type', 'FVG').title()} FVG nearby")
        if structure.get("mean_reversion_risk"):
            summary_parts.append("⚠️ Far from VWAP (mean reversion risk)")
        
        if not summary_parts:
            return "Advanced Analysis: Normal market conditions"
        
        return "Advanced Analysis: " + " | ".join(summary_parts)
