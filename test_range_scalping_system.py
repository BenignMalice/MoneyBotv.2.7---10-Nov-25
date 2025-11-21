"""
Comprehensive Test Suite for Range Scalping System
Tests all phases: Phase 1 (Core Infrastructure), Phase 2 (Early Exit), Phase 3 (Strategies), Phase 4 (Integration)
"""

import asyncio
import logging
import sys
from pathlib import Path
from datetime import datetime
from typing import Dict, Any

# Add project root to path
project_root = Path(__file__).parent
sys.path.insert(0, str(project_root))

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Test imports with graceful handling
IMPORTS_SUCCESS = True
try:
    from infra.range_boundary_detector import RangeBoundaryDetector, RangeStructure
except ImportError as e:
    logger.warning(f"⚠️ RangeBoundaryDetector import failed: {e}")
    IMPORTS_SUCCESS = False

try:
    from infra.range_scalping_risk_filters import RangeScalpingRiskFilters
except ImportError as e:
    logger.warning(f"⚠️ RangeScalpingRiskFilters import failed: {e}")

try:
    from infra.range_scalping_strategies import (
        VWAPMeanReversionStrategy,
        BollingerBandFadeStrategy,
        PDHPDLRejectionStrategy,
        RSIBounceStrategy,
        LiquiditySweepReversalStrategy
    )
except ImportError as e:
    logger.warning(f"⚠️ Strategies import failed: {e}")

try:
    from infra.range_scalping_scorer import RangeScalpingScorer
except ImportError as e:
    logger.warning(f"⚠️ RangeScalpingScorer import failed: {e}")

try:
    from infra.range_scalping_exit_manager import RangeScalpingExitManager, ErrorHandler
except ImportError as e:
    logger.warning(f"⚠️ ExitManager import failed: {e}")

try:
    from infra.range_scalping_monitor import RangeScalpingMonitor
except ImportError as e:
    logger.warning(f"⚠️ Monitor import failed: {e}")

try:
    from config.range_scalping_config_loader import load_range_scalping_config, load_rr_config
except ImportError as e:
    logger.warning(f"⚠️ Config loader import failed: {e}")

try:
    from config.lot_sizing import get_lot_size_for_range_scalp
except ImportError as e:
    logger.warning(f"⚠️ Lot sizing import failed: {e}")


class RangeScalpingSystemTester:
    """Comprehensive test suite for range scalping system"""
    
    def __init__(self):
        self.config = None
        self.rr_config = None
        self.test_results = {
            "phase1": {"passed": 0, "failed": 0, "tests": []},
            "phase2": {"passed": 0, "failed": 0, "tests": []},
            "phase3": {"passed": 0, "failed": 0, "tests": []},
            "phase4": {"passed": 0, "failed": 0, "tests": []}
        }
    
    def load_configs(self):
        """Test Phase 1: Config loading"""
        try:
            self.config = load_range_scalping_config()
            self.rr_config = load_rr_config()
            
            assert self.config is not None, "Main config failed to load"
            assert self.rr_config is not None, "R:R config failed to load"
            assert self.config.get("enabled") is not None, "Config missing 'enabled' field"
            
            self.test_results["phase1"]["passed"] += 1
            self.test_results["phase1"]["tests"].append({
                "name": "Config Loading",
                "status": "PASS",
                "message": f"Configs loaded: version {self.config.get('_config_version', 'unknown')}"
            })
            logger.info("✅ Phase 1: Config loading PASSED")
            return True
        except Exception as e:
            self.test_results["phase1"]["failed"] += 1
            self.test_results["phase1"]["tests"].append({
                "name": "Config Loading",
                "status": "FAIL",
                "message": str(e)
            })
            logger.error(f"❌ Phase 1: Config loading FAILED: {e}")
            return False
    
    def test_range_boundary_detector(self):
        """Test Phase 1: Range Boundary Detector"""
        try:
            from infra.range_boundary_detector import RangeBoundaryDetector, RangeStructure
            detector = RangeBoundaryDetector()
            
            # Test critical gap calculation
            range_high = 110000.0
            range_low = 109000.0
            gaps = detector.calculate_critical_gaps(range_high, range_low)
            
            assert gaps is not None, "Critical gaps calculation failed"
            assert gaps.upper_zone_start > gaps.upper_zone_end, "Invalid upper zone"
            assert gaps.lower_zone_start < gaps.lower_zone_end, "Invalid lower zone"
            
            # Test range expansion
            range_data = RangeStructure(
                range_type="session",
                range_high=range_high,
                range_low=range_low,
                range_mid=(range_high + range_low) / 2,
                range_width_atr=100.0,
                critical_gaps=gaps,
                touch_count={},
                validated=False,
                nested_ranges=None,
                expansion_state="stable",
                invalidation_signals=[]
            )
            
            expansion_state = detector.check_range_expansion(range_data, current_volatility=1.0)
            assert expansion_state in ["forming", "expanding", "contracting", "stable"], f"Invalid expansion state: {expansion_state}"
            
            self.test_results["phase1"]["passed"] += 1
            self.test_results["phase1"]["tests"].append({
                "name": "Range Boundary Detector",
                "status": "PASS",
                "message": f"Range expansion state: {expansion_state}"
            })
            logger.info("✅ Phase 1: Range Boundary Detector PASSED")
            return True
        except Exception as e:
            self.test_results["phase1"]["failed"] += 1
            self.test_results["phase1"]["tests"].append({
                "name": "Range Boundary Detector",
                "status": "FAIL",
                "message": str(e)
            })
            logger.error(f"❌ Phase 1: Range Boundary Detector FAILED: {e}")
            return False
    
    def test_risk_filters(self):
        """Test Phase 1: Risk Filters"""
        try:
            from infra.range_boundary_detector import RangeBoundaryDetector
            from infra.range_scalping_risk_filters import RangeScalpingRiskFilters
            
            if not self.config:
                raise ValueError("Config not loaded")
            
            filters = RangeScalpingRiskFilters(self.config)
            detector = RangeBoundaryDetector()
            
            # Test effective ATR calculation
            atr_5m = 100.0
            bb_width = 0.02
            price_mid = 110000.0
            effective_atr = filters.calculate_effective_atr(atr_5m, bb_width, price_mid)
            
            assert effective_atr > 0, "Effective ATR must be positive"
            assert effective_atr >= atr_5m, "Effective ATR should be >= ATR_5m"
            
            # Test VWAP momentum
            vwap_values = [109900.0, 109950.0, 110000.0, 110050.0, 110100.0]
            momentum = filters.calculate_vwap_momentum(vwap_values, effective_atr, price_mid)
            
            assert isinstance(momentum, float), "VWAP momentum must be float"
            
            # Test 3-confluence rule
            range_data = RangeStructure(
                range_type="session",
                range_high=110000.0,
                range_low=109000.0,
                range_mid=109500.0,
                range_width_atr=effective_atr,
                critical_gaps=detector.calculate_critical_gaps(110000.0, 109000.0),
                touch_count={"high": 2, "low": 2},
                validated=True,
                nested_ranges=None,
                expansion_state="stable",
                invalidation_signals=[]
            )
            
            score, components, missing = filters.check_3_confluence_rule_weighted(
                range_data=range_data,
                price_position=0.5,
                signals={"rsi": 30, "rejection_wick": False, "tape_pressure": "BULLISH"},
                atr=effective_atr
            )
            
            assert 0 <= score <= 100, f"Confluence score must be 0-100, got {score}"
            assert isinstance(components, dict), "Component scores must be dict"
            
            self.test_results["phase1"]["passed"] += 1
            self.test_results["phase1"]["tests"].append({
                "name": "Risk Filters",
                "status": "PASS",
                "message": f"Effective ATR: {effective_atr:.2f}, Confluence Score: {score}/100"
            })
            logger.info("✅ Phase 1: Risk Filters PASSED")
            return True
        except Exception as e:
            self.test_results["phase1"]["failed"] += 1
            self.test_results["phase1"]["tests"].append({
                "name": "Risk Filters",
                "status": "FAIL",
                "message": str(e)
            })
            logger.error(f"❌ Phase 1: Risk Filters FAILED: {e}")
            return False
    
    def test_strategies(self):
        """Test Phase 3: Strategies"""
        try:
            from infra.range_boundary_detector import RangeBoundaryDetector
            from infra.range_scalping_strategies import (
                VWAPMeanReversionStrategy,
                BollingerBandFadeStrategy,
                PDHPDLRejectionStrategy,
                RSIBounceStrategy,
                LiquiditySweepReversalStrategy
            )
            
            if not self.config or not self.rr_config:
                raise ValueError("Configs not loaded")
            
            detector = RangeBoundaryDetector()
            
            # Test each strategy initialization
            strategies = [
                VWAPMeanReversionStrategy(self.config, self.rr_config),
                BollingerBandFadeStrategy(self.config, self.rr_config),
                PDHPDLRejectionStrategy(self.config, self.rr_config),
                RSIBounceStrategy(self.config, self.rr_config),
                LiquiditySweepReversalStrategy(self.config, self.rr_config)
            ]
            
            for strategy in strategies:
                assert strategy.strategy_name, f"{strategy.__class__.__name__} missing strategy_name"
                assert strategy.min_rr > 0, f"{strategy.__class__.__name__} invalid min_rr"
                assert strategy.target_rr >= strategy.min_rr, f"{strategy.__class__.__name__} target_rr < min_rr"
                assert strategy.max_rr >= strategy.target_rr, f"{strategy.__class__.__name__} max_rr < target_rr"
            
            # Test SL/TP calculation
            test_strategy = strategies[0]
            entry_price = 110000.0
            direction = "BUY"
            effective_atr = 100.0
            
            range_data = RangeStructure(
                range_type="session",
                range_high=110000.0,
                range_low=109000.0,
                range_mid=109500.0,
                range_width_atr=effective_atr,
                critical_gaps=detector.calculate_critical_gaps(110000.0, 109000.0),
                touch_count={},
                validated=True,
                nested_ranges=None,
                expansion_state="stable",
                invalidation_signals=[]
            )
            
            stop_loss = test_strategy.calculate_stop_loss(
                entry_price, direction, effective_atr, range_data
            )
            take_profit = test_strategy.calculate_take_profit(
                entry_price, direction, stop_loss, effective_atr
            )
            
            assert stop_loss < entry_price if direction == "BUY" else stop_loss > entry_price, "Invalid SL direction"
            assert take_profit > entry_price if direction == "BUY" else take_profit < entry_price, "Invalid TP direction"
            
            self.test_results["phase3"]["passed"] += 1
            self.test_results["phase3"]["tests"].append({
                "name": "Strategy Initialization & Calculations",
                "status": "PASS",
                "message": f"All 5 strategies initialized. Example: Entry={entry_price}, SL={stop_loss:.2f}, TP={take_profit:.2f}"
            })
            logger.info("✅ Phase 3: Strategies PASSED")
            return True
        except Exception as e:
            self.test_results["phase3"]["failed"] += 1
            self.test_results["phase3"]["tests"].append({
                "name": "Strategy Initialization & Calculations",
                "status": "FAIL",
                "message": str(e)
            })
            logger.error(f"❌ Phase 3: Strategies FAILED: {e}")
            return False
    
    def test_strategy_scorer(self):
        """Test Phase 3: Strategy Scorer"""
        try:
            from infra.range_scalping_scorer import RangeScalpingScorer
            
            if not self.config or not self.rr_config:
                raise ValueError("Configs not loaded")
            
            scorer = RangeScalpingScorer(self.config, self.rr_config)
            
            # Test dynamic weighting
            mock_strategies = []  # Would need StrategyScore objects
            weighted = scorer.apply_dynamic_strategy_weights(mock_strategies, adx_h1=10.0, config=self.config)
            
            assert isinstance(weighted, list), "Dynamic weighting must return list"
            
            # Test conflict filtering
            filtered = scorer.check_strategy_conflicts(mock_strategies)
            assert isinstance(filtered, list), "Conflict filtering must return list"
            
            self.test_results["phase3"]["passed"] += 1
            self.test_results["phase3"]["tests"].append({
                "name": "Strategy Scorer",
                "status": "PASS",
                "message": "Scorer initialized and methods callable"
            })
            logger.info("✅ Phase 3: Strategy Scorer PASSED")
            return True
        except Exception as e:
            self.test_results["phase3"]["failed"] += 1
            self.test_results["phase3"]["tests"].append({
                "name": "Strategy Scorer",
                "status": "FAIL",
                "message": str(e)
            })
            logger.error(f"❌ Phase 3: Strategy Scorer FAILED: {e}")
            return False
    
    def test_exit_manager(self):
        """Test Phase 2: Exit Manager"""
        try:
            from infra.range_scalping_exit_manager import RangeScalpingExitManager, ErrorHandler
            
            if not self.config:
                raise ValueError("Config not loaded")
            
            error_handler = ErrorHandler(self.config.get("error_handling", {}))
            exit_manager = RangeScalpingExitManager(self.config, error_handler)
            
            # Test error handler
            result = error_handler.handle_error("test_error", {"message": "Test error"})
            assert isinstance(result, dict), "Error handler must return dict"
            assert "action_taken" in result, "Error handler result missing action_taken"
            
            # Test exit manager initialization
            assert exit_manager.active_trades is not None, "Exit manager missing active_trades"
            assert exit_manager.error_handler is not None, "Exit manager missing error_handler"
            
            # Test thread safety (check locks exist)
            assert hasattr(exit_manager, "state_lock"), "Exit manager missing state_lock"
            assert hasattr(exit_manager, "save_lock"), "Exit manager missing save_lock"
            
            self.test_results["phase2"]["passed"] += 1
            self.test_results["phase2"]["tests"].append({
                "name": "Exit Manager & Error Handler",
                "status": "PASS",
                "message": "Exit manager initialized with thread-safe locks"
            })
            logger.info("✅ Phase 2: Exit Manager PASSED")
            return True
        except Exception as e:
            self.test_results["phase2"]["failed"] += 1
            self.test_results["phase2"]["tests"].append({
                "name": "Exit Manager & Error Handler",
                "status": "FAIL",
                "message": str(e)
            })
            logger.error(f"❌ Phase 2: Exit Manager FAILED: {e}")
            return False
    
    def test_lot_sizing(self):
        """Test Phase 4: Lot Sizing Override"""
        try:
            from config.lot_sizing import get_lot_size_for_range_scalp
            lot_size = get_lot_size_for_range_scalp()
            
            assert lot_size == 0.01, f"Range scalp lot size must be 0.01, got {lot_size}"
            
            self.test_results["phase4"]["passed"] += 1
            self.test_results["phase4"]["tests"].append({
                "name": "Lot Sizing Override",
                "status": "PASS",
                "message": f"Fixed lot size: {lot_size}"
            })
            logger.info("✅ Phase 4: Lot Sizing PASSED")
            return True
        except Exception as e:
            self.test_results["phase4"]["failed"] += 1
            self.test_results["phase4"]["tests"].append({
                "name": "Lot Sizing Override",
                "status": "FAIL",
                "message": str(e)
            })
            logger.error(f"❌ Phase 4: Lot Sizing FAILED: {e}")
            return False
    
    def test_range_structure_serialization(self):
        """Test Phase 1: RangeStructure serialization"""
        try:
            from infra.range_boundary_detector import RangeBoundaryDetector
            
            detector = RangeBoundaryDetector()
            gaps = detector.calculate_critical_gaps(110000.0, 109000.0)
            
            range_data = RangeStructure(
                range_type="session",
                range_high=110000.0,
                range_low=109000.0,
                range_mid=109500.0,
                range_width_atr=100.0,
                critical_gaps=gaps,
                touch_count={"high": 2, "low": 2},
                validated=True,
                nested_ranges=None,
                expansion_state="stable",
                invalidation_signals=[]
            )
            
            # Test serialization
            data_dict = range_data.to_dict()
            assert isinstance(data_dict, dict), "to_dict() must return dict"
            assert "range_type" in data_dict, "Serialized dict missing range_type"
            assert "critical_gaps" in data_dict, "Serialized dict missing critical_gaps"
            
            # Test deserialization
            reconstructed = RangeStructure.from_dict(data_dict)
            assert reconstructed.range_type == range_data.range_type, "Deserialization failed: range_type"
            assert reconstructed.range_high == range_data.range_high, "Deserialization failed: range_high"
            assert reconstructed.range_low == range_data.range_low, "Deserialization failed: range_low"
            
            self.test_results["phase1"]["passed"] += 1
            self.test_results["phase1"]["tests"].append({
                "name": "RangeStructure Serialization",
                "status": "PASS",
                "message": "Serialization and deserialization working correctly"
            })
            logger.info("✅ Phase 1: RangeStructure Serialization PASSED")
            return True
        except Exception as e:
            self.test_results["phase1"]["failed"] += 1
            self.test_results["phase1"]["tests"].append({
                "name": "RangeStructure Serialization",
                "status": "FAIL",
                "message": str(e)
            })
            logger.error(f"❌ Phase 1: RangeStructure Serialization FAILED: {e}")
            return False
    
    def run_all_tests(self):
        """Run all test phases"""
        logger.info("=" * 80)
        logger.info("🧪 RANGE SCALPING SYSTEM - COMPREHENSIVE TEST SUITE")
        logger.info("=" * 80)
        
        # Phase 1: Core Infrastructure
        logger.info("\n📋 Phase 1: Core Infrastructure Tests")
        logger.info("-" * 80)
        self.load_configs()
        self.test_range_boundary_detector()
        self.test_risk_filters()
        self.test_range_structure_serialization()
        
        # Phase 2: Early Exit System
        logger.info("\n📋 Phase 2: Early Exit System Tests")
        logger.info("-" * 80)
        self.test_exit_manager()
        
        # Phase 3: Strategy Implementation
        logger.info("\n📋 Phase 3: Strategy Implementation Tests")
        logger.info("-" * 80)
        self.test_strategies()
        self.test_strategy_scorer()
        
        # Phase 4: Integration
        logger.info("\n📋 Phase 4: Integration Tests")
        logger.info("-" * 80)
        self.test_lot_sizing()
        
        # Print summary
        self.print_summary()
        
        return self.all_tests_passed()
    
    def all_tests_passed(self) -> bool:
        """Check if all tests passed"""
        total_passed = sum(phase["passed"] for phase in self.test_results.values())
        total_failed = sum(phase["failed"] for phase in self.test_results.values())
        return total_failed == 0
    
    def print_summary(self):
        """Print test summary"""
        logger.info("\n" + "=" * 80)
        logger.info("📊 TEST SUMMARY")
        logger.info("=" * 80)
        
        for phase_name, results in self.test_results.items():
            phase_display = phase_name.upper().replace("PHASE", "Phase ")
            total = results["passed"] + results["failed"]
            status = "✅ PASS" if results["failed"] == 0 else "❌ FAIL"
            
            logger.info(f"\n{phase_display}: {status} ({results['passed']}/{total} tests passed)")
            
            for test in results["tests"]:
                icon = "✅" if test["status"] == "PASS" else "❌"
                logger.info(f"  {icon} {test['name']}: {test['message']}")
        
        total_passed = sum(p["passed"] for p in self.test_results.values())
        total_failed = sum(p["failed"] for p in self.test_results.values())
        total_tests = total_passed + total_failed
        
        logger.info("\n" + "=" * 80)
        logger.info(f"TOTAL: {total_passed}/{total_tests} tests passed ({total_passed/total_tests*100:.1f}%)")
        logger.info("=" * 80)


if __name__ == "__main__":
    tester = RangeScalpingSystemTester()
    success = tester.run_all_tests()
    
    sys.exit(0 if success else 1)

