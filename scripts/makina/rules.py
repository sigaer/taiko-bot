"""Historical R0.1.1 replay imports; its seven-item shop is NOT the current shop.

Keep historical fixtures reproducible. Current balance work must use
simulate_r14_population with r14.common.config_snapshot, whose only purchase
source is collection_catalog.TITLES. Do not interpret R0 purchase paths as R1.4.
"""
from taiko_bot.makina.economy import Task, evaluate_week, load_rules

__all__ = ['Task', 'evaluate_week', 'load_rules']
