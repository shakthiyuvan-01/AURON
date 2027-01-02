#!/usr/bin/env python3
"""Tests for the version flag functionality"""

import unittest
from pathlib import Path
import sys

# Add the project root to the path so we can import main
sys.path.insert(0, str(Path(__file__).parent))

class TestVersionFlag(unittest.TestCase):
    
    def test_get_version_from_file(self):
        """Test that get_version function reads version from version.json"""
        # Import the actual function from main.py 
        from Application.core.main import get_version
        
        version = get_version()
        # Should return the version from version.json (1.0.42)
        self.assertEqual(version, "1.0.42")
    
    def test_get_version_function_exists(self):
        """Test that get_version function exists and is callable"""
        from Application.core.main import get_version
        
        # Verify the function exists and is callable
        self.assertTrue(callable(get_version))

if __name__ == '__main__':
    unittest.main()