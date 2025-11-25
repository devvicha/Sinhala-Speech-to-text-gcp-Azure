#!/usr/bin/env python3
"""
TTS Engine Demo
Demonstrates switching between Azure and GPT Voice TTS engines
"""

import os
import sys
import asyncio
from pathlib import Path

# Add src directory to path
sys.path.insert(0, str(Path(__file__).parent / 'src'))

from tts_handler import TTSHandler

def update_tts_engine(engine: str):
    """Update TTS_ENGINE environment variable"""
    os.environ['TTS_ENGINE'] = engine

async def demo_tts_engines():
    """Demonstrate both TTS engines"""
    print("🎭 TTS Engine Demonstration")
    print("=" * 50)
    
    # Demo GPT Voice TTS
    print("\n🔊 GPT Voice TTS Demo")
    print("-" * 30)
    update_tts_engine('gpt')
    
    try:
        gpt_tts = TTSHandler()
        engine_info = gpt_tts.get_engine_info()
        print(f"Engine: {engine_info['engine'].upper()}")
        print(f"Voice: {engine_info['voice']}")
        print(f"Speed: {engine_info.get('speed', 'N/A')}")
        
        # Banking greeting in English
        banking_text = (
            "Welcome to Sampath Bank. I am your AI assistant, ready to help you "
            "with your banking needs. How may I assist you today?"
        )
        
        print(f"\n📢 Speaking: {banking_text[:60]}...")
        success = await gpt_tts.speak_async(banking_text)
        print(f"✅ GPT Voice: {'Success' if success else 'Failed'}")
        gpt_tts.cleanup()
        
        # Wait before next demo
        await asyncio.sleep(2)
        
    except Exception as e:
        print(f"❌ GPT Voice Error: {e}")
    
    # Demo Azure TTS (if available)
    print("\n🔊 Azure TTS Demo")
    print("-" * 30)
    update_tts_engine('azure')
    
    try:
        azure_tts = TTSHandler()
        engine_info = azure_tts.get_engine_info()
        print(f"Engine: {engine_info['engine'].upper()}")
        print(f"Voice: {engine_info['voice']}")
        
        # Banking greeting in Sinhala
        sinhala_text = "ආයුබෝවන්. සම්පත් බැංකුවේ AI සහායකයා ලෙස ඔබට සේවය කිරීමට සුදානමිනි."
        
        print(f"\n📢 Speaking: {sinhala_text}")
        success = await azure_tts.speak_async(sinhala_text)
        print(f"✅ Azure TTS: {'Success' if success else 'Failed'}")
        azure_tts.cleanup()
        
    except Exception as e:
        print(f"❌ Azure TTS Error: {e}")
    
    print("\n🎉 Demo Complete!")
    print("\nTo switch engines permanently:")
    print("  python switch_tts.py azure")
    print("  python switch_tts.py gpt")

def quick_test():
    """Quick test of current TTS engine"""
    print("⚡ Quick TTS Test")
    print("=" * 20)
    
    try:
        tts = TTSHandler()
        info = tts.get_engine_info()
        print(f"Current Engine: {info['engine'].upper()} - {info['voice']}")
        
        if info['engine'] == 'azure':
            test_text = "ආයුබෝවන්. TTS පරීක්ෂණයකි."
        else:
            test_text = "Hello, this is a TTS test."
        
        print(f"Test Text: {test_text}")
        success = tts.speak(test_text)
        print(f"Result: {'✅ Success' if success else '❌ Failed'}")
        tts.cleanup()
        
    except Exception as e:
        print(f"❌ Error: {e}")

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == 'quick':
        quick_test()
    else:
        asyncio.run(demo_tts_engines())
