"""
Volatility Regime Detector - Phase 1 Implementation

Detects market volatility regimes (STABLE, TRANSITIONAL, VOLATILE) using:
- ATR ratio analysis (ATR(14) / ATR(50))
- Bollinger Band width evaluation
- ADX threshold checking
- Multi-timeframe weighting (M5: 20%, M15: 30%, H1: 50%)
- Persistence filters to prevent false signals
- Regime Inertia Coefficient to prevent rapid flips
- Auto-Cooldown Mechanism to ignore fast reversals
- Volume confirmation for volatile regimes

Phase 1: Foundation & Detection
"""
import logging
import numpy as np
import pandas as pd
from typing import Dict, Any, Optional, Tuple, List
from datetime import datetime, timedelta
from enum import Enum
import uuid
import json

logger = logging.getLogger(__name__)


class VolatilityRegime(Enum):
    """Volatility regime classifications"""
    STABLE = "STABLE"
    TRANSITIONAL = "TRANSITIONAL"
    VOLATILE = "VOLATILE"


class RegimeDetector:
    """Volatility regime detection system"""
    
    # Thresholds (using parameter bands to prevent over-optimization)
    ATR_RATIO_STABLE = 1.2  # Below this = STABLE
    ATR_RATIO_TRANSITIONAL_LOW = 1.2
    ATR_RATIO_TRANSITIONAL_HIGH = 1.4  # Between 1.2-1.4 = TRANSITIONAL
    ATR_RATIO_VOLATILE = 1.4  # Above this = VOLATILE
    
    BOLLINGER_WIDTH_MULTIPLIER_STABLE = 1.5  # Below this = STABLE
    BOLLINGER_WIDTH_MULTIPLIER_TRANSITIONAL = 1.8  # Between 1.5-1.8 = TRANSITIONAL
    BOLLINGER_WIDTH_MULTIPLIER_VOLATILE = 1.8  # Above this = VOLATILE
    
    ADX_THRESHOLD_WEAK = 20  # Below this = weak/no trend
    ADX_THRESHOLD_STRONG = 25  # Above this = strong trend
    
    # Multi-timeframe weights
    TIMEFRAME_WEIGHTS = {
        "M5": 0.20,   # 20%
        "M15": 0.30,  # 30%
        "H1": 0.50    # 50%
    }
    
    # Persistence filter: require N consecutive candles showing same regime
    PERSISTENCE_REQUIRED = 3
    
    # Regime Inertia: minimum candles a regime must hold before changing
    INERTIA_MIN_HOLD = 5
    
    # Auto-Cooldown: ignore reversals within N candles
    COOLDOWN_WINDOW = 2
    
    # Volume confirmation: require volume spike when ATR increases
    VOLUME_SPIKE_THRESHOLD = 1.5  # 150% of average
    
    def __init__(self):
        """Initialize the regime detector"""
        # State tracking for persistence and inertia
        self._regime_history: Dict[str, List[Tuple[datetime, VolatilityRegime, float]]] = {}
        self._last_regime_change: Dict[str, datetime] = {}
        self._cooldown_until: Dict[str, datetime] = {}
        self._last_regime: Dict[str, VolatilityRegime] = {}  # Track last confirmed regime for change detection
    
    def detect_regime(
        self,
        symbol: str,
        timeframe_data: Dict[str, Dict[str, Any]],
        current_time: Optional[datetime] = None
    ) -> Dict[str, Any]:
        """
        Detect volatility regime for a symbol across multiple timeframes
        
        Args:
            symbol: Trading symbol (e.g., 'BTCUSDc')
            timeframe_data: Dict with keys 'M5', 'M15', 'H1' containing:
                - 'rates': numpy array of OHLCV data
                - 'atr_14': ATR(14) value
                - 'atr_50': ATR(50) value
                - 'bb_upper': Bollinger Band upper
                - 'bb_lower': Bollinger Band lower
                - 'bb_middle': Bollinger Band middle (SMA)
                - 'adx': ADX(14) value
                - 'volume': Volume array
            current_time: Current timestamp (defaults to now)
        
        Returns:
            Dict with:
                - 'regime': VolatilityRegime enum
                - 'confidence': float (0-100)
                - 'indicators': Dict of indicator values per timeframe
                - 'reasoning': str explanation
                - 'atr_ratio': float composite ATR ratio
                - 'bb_width_ratio': float composite BB width ratio
                - 'adx_composite': float composite ADX
        """
        if current_time is None:
            current_time = datetime.now()
        
        # Initialize symbol history if needed
        if symbol not in self._regime_history:
            self._regime_history[symbol] = []
            self._last_regime_change[symbol] = current_time
        
        try:
            # Calculate indicators for each timeframe
            indicators = {}
            atr_ratios = {}
            bb_width_ratios = {}
            adx_values = {}
            volume_confirmed = {}
            
            for tf_name in ["M5", "M15", "H1"]:
                if tf_name not in timeframe_data:
                    logger.warning(f"Missing {tf_name} data for {symbol}")
                    continue
                
                tf_data = timeframe_data[tf_name]
                indicators[tf_name] = self._calculate_timeframe_indicators(tf_data, tf_name)
                
                atr_ratios[tf_name] = indicators[tf_name]["atr_ratio"]
                bb_width_ratios[tf_name] = indicators[tf_name]["bb_width_ratio"]
                adx_values[tf_name] = indicators[tf_name]["adx"]
                volume_confirmed[tf_name] = indicators[tf_name]["volume_confirmed"]
            
            if not indicators:
                raise ValueError(f"No timeframe data available for {symbol}")
            
            # Calculate composite indicators (weighted by timeframe)
            composite_atr_ratio = self._weighted_average(
                atr_ratios,
                RegimeDetector.TIMEFRAME_WEIGHTS
            )
            composite_bb_width = self._weighted_average(
                bb_width_ratios,
                RegimeDetector.TIMEFRAME_WEIGHTS
            )
            composite_adx = self._weighted_average(
                adx_values,
                RegimeDetector.TIMEFRAME_WEIGHTS
            )
            
            # Check volume confirmation (at least one timeframe must confirm)
            volume_confirmed_composite = any(volume_confirmed.values())
            
            # Classify regime based on composite indicators
            regime = self._classify_regime(
                composite_atr_ratio,
                composite_bb_width,
                composite_adx,
                volume_confirmed_composite
            )
            
            # Apply persistence filter
            regime = self._apply_persistence_filter(symbol, regime, current_time)
            
            # Apply inertia coefficient
            regime = self._apply_inertia_coefficient(symbol, regime, current_time)
            
            # Apply cooldown mechanism
            regime = self._apply_cooldown(symbol, regime, current_time)
            
            # Calculate confidence score
            confidence = self._calculate_confidence(
                composite_atr_ratio,
                composite_bb_width,
                composite_adx,
                volume_confirmed_composite,
                indicators
            )
            
            # Generate reasoning
            reasoning = self._generate_reasoning(
                regime,
                composite_atr_ratio,
                composite_bb_width,
                composite_adx,
                volume_confirmed_composite,
                indicators
            )
            
            # Check for regime change and log event (after all filters applied)
            last_regime = self._last_regime.get(symbol)
            if last_regime is not None and regime != last_regime:
                # Regime change detected - log event
                self._log_regime_change(
                    symbol=symbol,
                    old_regime=last_regime,
                    new_regime=regime,
                    confidence=confidence,
                    atr_ratio=composite_atr_ratio,
                    bb_width_ratio=composite_bb_width,
                    adx=composite_adx,
                    timestamp=current_time
                )
            
            # Update last regime
            self._last_regime[symbol] = regime
            
            # Store in history
            self._regime_history[symbol].append((current_time, regime, confidence))
            
            # Keep only last 100 entries per symbol
            if len(self._regime_history[symbol]) > 100:
                self._regime_history[symbol] = self._regime_history[symbol][-100:]
            
            return {
                "regime": regime,
                "confidence": confidence,
                "indicators": indicators,
                "reasoning": reasoning,
                "atr_ratio": composite_atr_ratio,
                "bb_width_ratio": composite_bb_width,
                "adx_composite": composite_adx,
                "volume_confirmed": volume_confirmed_composite,
                "timestamp": current_time.isoformat()
            }
            
        except Exception as e:
            logger.error(f"Error detecting regime for {symbol}: {e}", exc_info=True)
            # Return default stable regime on error
            return {
                "regime": VolatilityRegime.STABLE,
                "confidence": 0.0,
                "indicators": {},
                "reasoning": f"Error during detection: {str(e)}",
                "atr_ratio": 1.0,
                "bb_width_ratio": 1.0,
                "adx_composite": 0.0,
                "volume_confirmed": False,
                "timestamp": current_time.isoformat() if current_time else datetime.now().isoformat()
            }
    
    def _calculate_timeframe_indicators(
        self,
        tf_data: Dict[str, Any],
        tf_name: str
    ) -> Dict[str, Any]:
        """Calculate indicators for a single timeframe"""
        try:
            rates = tf_data.get("rates")
            
            # Convert to DataFrame if needed
            df = None
            if rates is not None:
                if isinstance(rates, pd.DataFrame):
                    df = rates
                elif isinstance(rates, np.ndarray):
                    # Handle numpy array from MT5
                    if len(rates.shape) == 2 and rates.shape[1] >= 5:
                        df = pd.DataFrame(rates, columns=['time', 'open', 'high', 'low', 'close', 'tick_volume', 'spread', 'real_volume'])
                    else:
                        # Structured array
                        try:
                            df = pd.DataFrame(rates)
                        except:
                            df = None
                elif isinstance(rates, list):
                    # Handle list of dictionaries
                    if len(rates) > 0 and isinstance(rates[0], dict):
                        df = pd.DataFrame(rates)
                    elif len(rates) > 0:
                        # Try to convert
                        try:
                            df = pd.DataFrame(rates)
                        except:
                            df = None
            
            # If no DataFrame, we can still work with provided indicators
            # df is optional - we can use provided ATR/BB/ADX values
            
            # Get ATR values (prefer provided values)
            atr_14 = tf_data.get("atr_14") or tf_data.get("atr14")  # Support both formats
            atr_50 = tf_data.get("atr_50")
            
            # Calculate ATR ratio
            if atr_14 is not None and atr_50 is not None and atr_50 > 0:
                # Use provided ATR values
                atr_ratio = atr_14 / atr_50
                logger.debug(f"{tf_name}: Using provided ATR values - ATR(14)={atr_14:.4f}, ATR(50)={atr_50:.4f}, ratio={atr_ratio:.2f}")
            elif atr_14 is not None and df is not None and len(df) >= 50:
                # Have ATR(14) but need ATR(50) - calculate it
                try:
                    atr_50_calc = self._calculate_atr(df, 50)
                    if atr_50_calc > 0:
                        atr_ratio = atr_14 / atr_50_calc
                        atr_50 = atr_50_calc
                        logger.debug(f"{tf_name}: Calculated ATR(50) from data - ATR(14)={atr_14:.4f}, ATR(50)={atr_50:.4f}, ratio={atr_ratio:.2f}")
                    else:
                        atr_ratio = 1.0
                        atr_50 = None
                        logger.warning(f"Could not calculate ATR(50) for {tf_name} (result=0), using default ratio 1.0")
                except Exception as e:
                    atr_ratio = 1.0
                    atr_50 = None
                    logger.warning(f"Error calculating ATR(50) for {tf_name}: {e}, using default ratio 1.0")
            elif df is not None and len(df) >= 50:
                # Calculate both ATRs from DataFrame
                try:
                    atr_14_calc = self._calculate_atr(df, 14)
                    atr_50_calc = self._calculate_atr(df, 50)
                    if atr_50_calc > 0:
                        atr_ratio = atr_14_calc / atr_50_calc
                        atr_14 = atr_14_calc
                        atr_50 = atr_50_calc
                        logger.debug(f"{tf_name}: Calculated ATR from data - ATR(14)={atr_14:.4f}, ATR(50)={atr_50:.4f}, ratio={atr_ratio:.2f}")
                    else:
                        atr_ratio = 1.0
                        atr_14 = None
                        atr_50 = None
                        logger.warning(f"Could not calculate ATR for {tf_name} (atr_50=0), using default 1.0")
                except Exception as e:
                    atr_ratio = 1.0
                    atr_14 = None
                    atr_50 = None
                    logger.warning(f"Error calculating ATR for {tf_name}: {e}, using default 1.0")
            else:
                # No data available - use defaults
                atr_ratio = 1.0
                if atr_14 is None:
                    atr_14 = None
                if atr_50 is None:
                    atr_50 = None
                logger.debug(f"{tf_name}: Using default ATR ratio 1.0 (no data available)")
            
            # Get Bollinger Bands
            bb_upper = tf_data.get("bb_upper")
            bb_lower = tf_data.get("bb_lower")
            bb_middle = tf_data.get("bb_middle")
            
            # Calculate BB width ratio
            if bb_upper is not None and bb_lower is not None and bb_middle is not None:
                # BB width = (upper - lower) / middle
                bb_width = (bb_upper - bb_lower) / bb_middle if bb_middle > 0 else 0
                
                # Calculate 20-day median of BB width for comparison
                try:
                    if isinstance(df, pd.DataFrame) and len(df) >= 20:
                        # Calculate historical BB widths
                        historical_widths = []
                        for i in range(20, len(df)):
                            if i < len(df):
                                try:
                                    hist_upper = df.iloc[i-20:i]['high'].max()
                                    hist_lower = df.iloc[i-20:i]['low'].min()
                                    hist_middle = df.iloc[i-20:i]['close'].mean()
                                    if hist_middle > 0:
                                        hist_width = (hist_upper - hist_lower) / hist_middle
                                        historical_widths.append(hist_width)
                                except (KeyError, IndexError):
                                    continue
                        
                        if historical_widths:
                            median_width = np.median(historical_widths)
                            bb_width_ratio = bb_width / median_width if median_width > 0 else 1.0
                        else:
                            # Fallback: use provided BB width directly
                            bb_width_ratio = bb_width / 0.02 if bb_width > 0 else 1.0  # Assume 2% median as fallback
                    else:
                        # Fallback: use provided BB width directly
                        bb_width_ratio = bb_width / 0.02 if bb_width > 0 else 1.0
                except Exception as e:
                    logger.warning(f"Error calculating BB width ratio for {tf_name}: {e}, using provided width")
                    bb_width_ratio = bb_width / 0.02 if bb_width > 0 else 1.0
            else:
                # Fallback: calculate BB ourselves if possible
                try:
                    if isinstance(df, pd.DataFrame) and len(df) >= 20 and 'close' in df.columns:
                        from infra.feature_builder_advanced import FeatureBuilderAdvanced
                        # Use a simple BB calculation
                        sma = df['close'].rolling(20).mean()
                        std = df['close'].rolling(20).std()
                        if len(sma) > 0 and not pd.isna(sma.iloc[-1]):
                            bb_middle_calc = sma.iloc[-1]
                            bb_width_calc = (std.iloc[-1] * 4) / bb_middle_calc if bb_middle_calc > 0 else 0.02
                            bb_width_ratio = bb_width_calc / 0.02  # Normalize to 2% median
                        else:
                            bb_width_ratio = 1.0
                    else:
                        bb_width_ratio = 1.0
                except Exception as e:
                    logger.warning(f"Could not calculate BB width ratio for {tf_name}: {e}, using default 1.0")
                    bb_width_ratio = 1.0
            
            # Get ADX
            adx = tf_data.get("adx")
            if adx is None:
                adx = 0.0
                logger.warning(f"No ADX value for {tf_name}, using 0.0")
            
            # Check volume confirmation
            volume_confirmed = True  # Default to True if volume check fails
            if "volume" in tf_data and tf_data["volume"] is not None:
                volume_array = tf_data["volume"]
                if len(volume_array) > 0:
                    current_volume = volume_array[-1] if hasattr(volume_array, '__getitem__') else volume_array
                    avg_volume = np.mean(volume_array) if len(volume_array) > 0 else current_volume
                    
                    # Volume confirmation: if ATR is rising, volume should also be elevated
                    if atr_ratio > 1.3:  # ATR is elevated
                        if avg_volume > 0:
                            volume_ratio = current_volume / avg_volume
                            volume_confirmed = volume_ratio >= RegimeDetector.VOLUME_SPIKE_THRESHOLD
                        else:
                            volume_confirmed = True  # Can't confirm if no volume data
                    else:
                        volume_confirmed = True  # No volume confirmation needed for stable regimes
            
            return {
                "atr_ratio": atr_ratio,
                "bb_width_ratio": bb_width_ratio,
                "adx": adx,
                "volume_confirmed": volume_confirmed,
                "atr_14": atr_14,
                "atr_50": atr_50
            }
            
        except Exception as e:
            logger.error(f"Error calculating indicators for {tf_name}: {e}", exc_info=True)
            return {
                "atr_ratio": 1.0,
                "bb_width_ratio": 1.0,
                "adx": 0.0,
                "volume_confirmed": True,
                "atr_14": None,
                "atr_50": None
            }
    
    def _calculate_atr(self, df: pd.DataFrame, period: int) -> float:
        """Calculate Average True Range"""
        try:
            if len(df) < period + 1:
                return 0.0
            
            high = df['high'].values
            low = df['low'].values
            close = df['close'].values
            
            # Calculate True Range
            tr_list = []
            for i in range(1, len(df)):
                tr1 = high[i] - low[i]
                tr2 = abs(high[i] - close[i-1])
                tr3 = abs(low[i] - close[i-1])
                tr = max(tr1, tr2, tr3)
                tr_list.append(tr)
            
            if len(tr_list) >= period:
                # ATR = SMA of TR
                atr = np.mean(tr_list[-period:])
                return atr
            else:
                return 0.0
                
        except Exception as e:
            logger.error(f"Error calculating ATR: {e}", exc_info=True)
            return 0.0
    
    def _weighted_average(
        self,
        values: Dict[str, float],
        weights: Dict[str, float]
    ) -> float:
        """Calculate weighted average of values"""
        total = 0.0
        total_weight = 0.0
        
        for key, value in values.items():
            if key in weights:
                weight = weights[key]
                total += value * weight
                total_weight += weight
        
        if total_weight > 0:
            return total / total_weight
        else:
            # Fallback: simple average
            if values:
                return sum(values.values()) / len(values)
            return 1.0
    
    def _classify_regime(
        self,
        atr_ratio: float,
        bb_width_ratio: float,
        adx: float,
        volume_confirmed: bool
    ) -> VolatilityRegime:
        """Classify regime based on composite indicators"""
        # Count signals for each regime
        volatile_signals = 0
        stable_signals = 0
        
        # ATR ratio signals
        if atr_ratio >= RegimeDetector.ATR_RATIO_VOLATILE:
            volatile_signals += 1
        elif atr_ratio <= RegimeDetector.ATR_RATIO_STABLE:
            stable_signals += 1
        
        # BB width signals
        if bb_width_ratio >= RegimeDetector.BOLLINGER_WIDTH_MULTIPLIER_VOLATILE:
            volatile_signals += 1
        elif bb_width_ratio <= RegimeDetector.BOLLINGER_WIDTH_MULTIPLIER_STABLE:
            stable_signals += 1
        
        # ADX signals (high ADX = strong trend, but check for reversals)
        if adx >= RegimeDetector.ADX_THRESHOLD_STRONG:
            # High ADX can indicate volatile regime if paired with high ATR
            if atr_ratio >= RegimeDetector.ATR_RATIO_TRANSITIONAL_LOW:
                volatile_signals += 0.5  # Half signal
        elif adx <= RegimeDetector.ADX_THRESHOLD_WEAK:
            stable_signals += 0.5
        
        # Classify based on majority
        if volatile_signals >= 2 and volume_confirmed:
            return VolatilityRegime.VOLATILE
        elif stable_signals >= 2:
            return VolatilityRegime.STABLE
        else:
            return VolatilityRegime.TRANSITIONAL
    
    def _apply_persistence_filter(
        self,
        symbol: str,
        proposed_regime: VolatilityRegime,
        current_time: datetime
    ) -> VolatilityRegime:
        """Apply persistence filter: require N consecutive candles"""
        history = self._regime_history.get(symbol, [])
        
        if len(history) < RegimeDetector.PERSISTENCE_REQUIRED:
            # Not enough history, return proposed regime
            return proposed_regime
        
        # Check last N entries
        recent_regimes = [regime for _, regime, _ in history[-RegimeDetector.PERSISTENCE_REQUIRED:]]
        
        # Check if all recent regimes match proposed regime
        if all(r == proposed_regime for r in recent_regimes):
            return proposed_regime
        
        # Not persistent enough, return last confirmed regime
        if history:
            return history[-1][1]  # Return last confirmed regime
        
        return proposed_regime
    
    def _apply_inertia_coefficient(
        self,
        symbol: str,
        proposed_regime: VolatilityRegime,
        current_time: datetime
    ) -> VolatilityRegime:
        """Apply inertia: prevent rapid regime changes"""
        history = self._regime_history.get(symbol, [])
        
        if len(history) < RegimeDetector.INERTIA_MIN_HOLD:
            return proposed_regime
        
        # Get last regime change time
        last_change = self._last_regime_change.get(symbol)
        if last_change is None:
            return proposed_regime
        
        # Count how long current regime has been active
        current_regime = history[-1][1] if history else proposed_regime
        regime_count = 0
        
        for _, regime, _ in reversed(history):
            if regime == current_regime:
                regime_count += 1
            else:
                break
        
        # If current regime hasn't held long enough, don't change
        if proposed_regime != current_regime:
            if regime_count < RegimeDetector.INERTIA_MIN_HOLD:
                return current_regime  # Keep current regime
        
        # Regime can change, update last change time
        if proposed_regime != current_regime:
            self._last_regime_change[symbol] = current_time
        
        return proposed_regime
    
    def _apply_cooldown(
        self,
        symbol: str,
        proposed_regime: VolatilityRegime,
        current_time: datetime
    ) -> VolatilityRegime:
        """Apply cooldown: ignore fast reversals"""
        cooldown_until = self._cooldown_until.get(symbol)
        
        if cooldown_until and current_time < cooldown_until:
            # Still in cooldown, return last confirmed regime
            history = self._regime_history.get(symbol, [])
            if history:
                return history[-1][1]
            return proposed_regime
        
        # Check for rapid reversal
        history = self._regime_history.get(symbol, [])
        if len(history) >= 2:
            last_regime = history[-1][1]
            prev_regime = history[-2][1]
            
            # If regime changed recently and now trying to change back, apply cooldown
            if last_regime != prev_regime and proposed_regime == prev_regime:
                # Rapid reversal detected, apply cooldown
                self._cooldown_until[symbol] = current_time + timedelta(minutes=RegimeDetector.COOLDOWN_WINDOW * 5)  # 5 min per candle as rough estimate
                return last_regime  # Keep current regime
        
        return proposed_regime
    
    def _calculate_confidence(
        self,
        atr_ratio: float,
        bb_width_ratio: float,
        adx: float,
        volume_confirmed: bool,
        indicators: Dict[str, Dict[str, Any]]
    ) -> float:
        """Calculate confidence score (0-100)"""
        confidence_factors = []
        
        # ATR ratio strength
        if atr_ratio >= RegimeDetector.ATR_RATIO_VOLATILE:
            atr_confidence = min(100, 70 + (atr_ratio - RegimeDetector.ATR_RATIO_VOLATILE) * 20)
        elif atr_ratio <= RegimeDetector.ATR_RATIO_STABLE:
            atr_confidence = min(100, 70 + (RegimeDetector.ATR_RATIO_STABLE - atr_ratio) * 20)
        else:
            atr_confidence = 60  # Transitional
        confidence_factors.append(atr_confidence)
        
        # BB width strength
        if bb_width_ratio >= RegimeDetector.BOLLINGER_WIDTH_MULTIPLIER_VOLATILE:
            bb_confidence = min(100, 70 + (bb_width_ratio - RegimeDetector.BOLLINGER_WIDTH_MULTIPLIER_VOLATILE) * 15)
        elif bb_width_ratio <= RegimeDetector.BOLLINGER_WIDTH_MULTIPLIER_STABLE:
            bb_confidence = min(100, 70 + (RegimeDetector.BOLLINGER_WIDTH_MULTIPLIER_STABLE - bb_width_ratio) * 15)
        else:
            bb_confidence = 60
        confidence_factors.append(bb_confidence)
        
        # ADX strength
        if adx >= RegimeDetector.ADX_THRESHOLD_STRONG:
            adx_confidence = min(100, 60 + (adx - RegimeDetector.ADX_THRESHOLD_STRONG) * 2)
        else:
            adx_confidence = 40
        confidence_factors.append(adx_confidence)
        
        # Volume confirmation bonus
        if volume_confirmed:
            volume_bonus = 10
        else:
            volume_bonus = -10  # Penalty for lack of volume confirmation
        confidence_factors.append(volume_bonus)
        
        # Multi-timeframe alignment bonus
        if len(indicators) >= 3:
            # Check if all timeframes agree
            atr_ratios = [ind["atr_ratio"] for ind in indicators.values()]
            if len(set([r >= self.ATR_RATIO_VOLATILE for r in atr_ratios])) == 1:
                alignment_bonus = 10  # All timeframes agree
            else:
                alignment_bonus = 0
        else:
            alignment_bonus = -5  # Penalty for missing timeframes
        
        # Calculate weighted average
        base_confidence = np.mean(confidence_factors[:3])  # ATR, BB, ADX
        base_confidence += volume_bonus
        base_confidence += alignment_bonus
        
        # Clamp to 0-100
        confidence = max(0, min(100, base_confidence))
        
        return round(confidence, 1)
    
    def _generate_reasoning(
        self,
        regime: VolatilityRegime,
        atr_ratio: float,
        bb_width_ratio: float,
        adx: float,
        volume_confirmed: bool,
        indicators: Dict[str, Dict[str, Any]]
    ) -> str:
        """Generate human-readable reasoning"""
        parts = []
        
        parts.append(f"ATR ratio: {atr_ratio:.2f}x")
        
        if bb_width_ratio > 0:
            parts.append(f"BB width: {bb_width_ratio:.2f}x median")
        
        parts.append(f"ADX: {adx:.1f}")
        
        if volume_confirmed:
            parts.append("Volume confirmed")
        else:
            parts.append("Volume not confirmed")
        
        # Add timeframe breakdown
        tf_breakdown = []
        for tf_name, ind_data in indicators.items():
            tf_breakdown.append(f"{tf_name}: ATR {ind_data['atr_ratio']:.2f}x")
        
        if tf_breakdown:
            parts.append(f"Timeframes: {', '.join(tf_breakdown)}")
        
        return " | ".join(parts)
    
    def get_regime_history(self, symbol: str, limit: int = 10) -> List[Dict[str, Any]]:
        """Get recent regime history for a symbol"""
        history = self._regime_history.get(symbol, [])
        
        result = []
        for timestamp, regime, confidence in history[-limit:]:
            result.append({
                "timestamp": timestamp.isoformat(),
                "regime": regime.value,
                "confidence": confidence
            })
        
        return result
    
    def _log_regime_change(
        self,
        symbol: str,
        old_regime: VolatilityRegime,
        new_regime: VolatilityRegime,
        confidence: float,
        atr_ratio: float,
        bb_width_ratio: float,
        adx: float,
        timestamp: datetime
    ) -> None:
        """
        Log regime change event with structured format
        
        Format includes:
        - event_id: Unique identifier
        - session_tag: Trading session (London/NY/Asian)
        - confidence_percentile: Confidence score
        - old_regime, new_regime: Regime transition
        - indicators: ATR ratio, BB width, ADX
        """
        try:
            import uuid
            from datetime import datetime
            
            # Generate unique event ID
            event_id = str(uuid.uuid4())
            
            # Determine trading session
            hour = timestamp.hour
            if 7 <= hour < 16:  # London session
                session_tag = "LONDON"
            elif 13 <= hour < 22:  # New York session (overlaps with London)
                session_tag = "NY"
            else:  # Asian session
                session_tag = "ASIAN"
            
            # Build structured event data
            event_data = {
                "event_id": event_id,
                "event_type": "REGIME_CHANGE",
                "timestamp": timestamp.isoformat(),
                "symbol": symbol,
                "session_tag": session_tag,
                "old_regime": old_regime.value if isinstance(old_regime, VolatilityRegime) else str(old_regime),
                "new_regime": new_regime.value if isinstance(new_regime, VolatilityRegime) else str(new_regime),
                "confidence": confidence,
                "confidence_percentile": confidence,  # Same as confidence for now
                "indicators": {
                    "atr_ratio": atr_ratio,
                    "bb_width_ratio": bb_width_ratio,
                    "adx": adx
                },
                "transition": f"{old_regime.value if isinstance(old_regime, VolatilityRegime) else str(old_regime)} → {new_regime.value if isinstance(new_regime, VolatilityRegime) else str(new_regime)}"
            }
            
            # Log to console
            logger.info(
                f"📊 Regime Change Event [{event_id[:8]}] {symbol}: "
                f"{event_data['old_regime']} → {event_data['new_regime']} "
                f"(Confidence: {confidence:.1f}%, Session: {session_tag})"
            )
            
            # Try to log to database if available
            try:
                self._log_to_database(event_data)
            except Exception as e:
                # Log but don't fail if database logging fails
                logger.debug(f"Could not log regime event to database: {e}")
            
        except Exception as e:
            logger.error(f"Error logging regime change: {e}", exc_info=True)
    
    def _log_to_database(self, event_data: Dict[str, Any]) -> None:
        """Log regime event to SQLite database"""
        try:
            import sqlite3
            from pathlib import Path
            
            db_path = Path("data/volatility_regime_events.sqlite")
            db_path.parent.mkdir(parents=True, exist_ok=True)
            
            conn = sqlite3.connect(str(db_path))
            cursor = conn.cursor()
            
            # Create table if it doesn't exist
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS regime_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT NOT NULL UNIQUE,
                    event_type TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    session_tag TEXT,
                    old_regime TEXT NOT NULL,
                    new_regime TEXT NOT NULL,
                    confidence REAL,
                    confidence_percentile REAL,
                    atr_ratio REAL,
                    bb_width_ratio REAL,
                    adx REAL,
                    transition TEXT,
                    indicators_json TEXT,
                    created_at TEXT NOT NULL
                )
            """)
            
            # Insert event
            cursor.execute("""
                INSERT INTO regime_events (
                    event_id, event_type, timestamp, symbol, session_tag,
                    old_regime, new_regime, confidence, confidence_percentile,
                    atr_ratio, bb_width_ratio, adx, transition, indicators_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                event_data["event_id"],
                event_data["event_type"],
                event_data["timestamp"],
                event_data["symbol"],
                event_data["session_tag"],
                event_data["old_regime"],
                event_data["new_regime"],
                event_data["confidence"],
                event_data["confidence_percentile"],
                event_data["indicators"]["atr_ratio"],
                event_data["indicators"]["bb_width_ratio"],
                event_data["indicators"]["adx"],
                event_data["transition"],
                json.dumps(event_data["indicators"]),
                datetime.now().isoformat()
            ))
            
            conn.commit()
            conn.close()
            
            logger.debug(f"✅ Regime event logged to database: {event_data['event_id'][:8]}")
            
        except Exception as e:
            logger.debug(f"Database logging failed (non-critical): {e}")
            # Don't raise - this is optional functionality

