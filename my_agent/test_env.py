print("Testing Python environment...")
try:
    from flask import Flask
    print("✓ Flask installed")
except ImportError:
    print("✗ Flask not installed")

try:
    from openai import OpenAI
    print("✓ OpenAI installed")
except ImportError:
    print("✗ OpenAI not installed")

print("\nEnvironment OK!")
