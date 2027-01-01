#!/usr/bin/env python3
"""
Unit tests for the AURON model fallback chain logic.
"""

import sys
import os
import unittest
from unittest.mock import patch, MagicMock

# Add the Application directory to the Python path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from core.providers.manager import ProviderManager, AI
from core.providers.gemini import GeminiProvider


class TestFallbackLogic(unittest.TestCase):
    
    def setUp(self):
        """Set up test fixtures before each test method."""
        # Reset the provider manager state for each test
        self.ai_manager = AI
        
    def test_provider_ordering(self):
        """Test that providers are ordered correctly from environment or defaults."""
        # Test default ordering
        order = self.ai_manager.chain
        self.assertIsInstance(order, list)
        
        # Check that all expected providers are present in the chain
        provider_names = [p.name for p in order]
        expected_providers = ['gemini', 'aimlapi', 'xkiro', 'openrouter', 'ollama', 'local_gguf']
        for provider in expected_providers:
            self.assertIn(provider, provider_names, f"Provider {provider} should be in the chain")
    
    def test_provider_availability(self):
        """Test that providers check availability correctly."""
        # Test that Gemini provider is available (it will depend on API key)
        gemini_provider = self.ai_manager.chain[0] if self.ai_manager.chain else None
        if gemini_provider:
            # Just verify the provider exists and has expected attributes
            self.assertIsNotNone(gemini_provider.name)
            self.assertTrue(hasattr(gemini_provider, 'available'))
    
    def test_fallback_behavior(self):
        """Test that fallback logic works when primary provider fails."""
        # Mock a failing provider to test fallback behavior
        with patch('core.providers.manager._ALL') as mock_all:
            # Create mock providers where first one fails and second succeeds
            failing_provider = MagicMock()
            failing_provider.name = "failing"
            failing_provider.available.return_value = True
            failing_provider.generate.side_effect = Exception("Provider failed")
            
            successful_provider = MagicMock()
            successful_provider.name = "successful" 
            successful_provider.available.return_value = True
            successful_provider.generate.return_value = "Test response"
            
            mock_all.__getitem__.side_effect = lambda x: {
                'failing': failing_provider,
                'successful': successful_provider
            }[x]
            
            # Create a new manager with these mocks
            manager = ProviderManager()
            manager.chain = [failing_provider, successful_provider]
            
            # Test that fallback works - should try first provider, fail, then use second
            result = manager._fast_call("generate", prompt="test")
            self.assertEqual(result, "Test response")


if __name__ == '__main__':
    unittest.main()