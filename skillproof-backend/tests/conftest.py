"""Shared pytest configuration — adds the backend root to sys.path so
all tests can import application modules without installing the package."""
import sys
import os

# Insert backend root so 'from services.xxx import' works in every test
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
