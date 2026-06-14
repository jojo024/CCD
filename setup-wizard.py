#!/usr/bin/env python3
"""
Quick setup script for Camera Control Dashboard.
Handles first-time initialization, .env creation, and database setup.

Usage:
    python setup.py --help
    python setup.py init        # First-time setup
    python setup.py validate    # Check configuration
"""

import os
import sys
import argparse
import secrets
import string
from pathlib import Path


class Colors:
    BLUE = "\033[94m"
    GREEN = "\033[92m"
    YELLOW = "\033[93m"
    RED = "\033[91m"
    BOLD = "\033[1m"
    END = "\033[0m"


def print_header(msg: str):
    print(f"\n{Colors.BOLD}{Colors.BLUE}▶ {msg}{Colors.END}")


def print_success(msg: str):
    print(f"  {Colors.GREEN}✓ {msg}{Colors.END}")


def print_warning(msg: str):
    print(f"  {Colors.YELLOW}⚠ {msg}{Colors.END}")


def print_error(msg: str):
    print(f"  {Colors.RED}✗ {msg}{Colors.END}")


def generate_secret_key(length: int = 32) -> str:
    """Generate a secure random secret key."""
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


def create_env_file():
    """Create .env file from template."""
    print_header("Creating .env configuration file")

    env_example = Path(".env.example")
    env_file = Path(".env")

    if not env_example.exists():
        print_error(".env.example not found")
        return False

    if env_file.exists():
        print_warning(".env already exists. Skipping creation.")
        return True

    # Read template
    content = env_example.read_text()

    # Generate credentials
    secret_key = generate_secret_key()
    content = content.replace("change-me-to-a-random-string", secret_key)

    # Write .env
    env_file.write_text(content)
    print_success(".env created")

    print_warning("Edit .env to configure your installation:")
    print("  - ADMIN_PASSWORD: Set a secure password")
    print("  - ALLOWED_ORIGINS: Set your server hostname/IP")
    print("  - Optional: LRC_HOST, BMD_API_TOKEN, routing protocols")

    return True


def validate_env():
    """Check .env configuration."""
    print_header("Validating configuration")

    env_file = Path(".env")
    if not env_file.exists():
        print_error(".env not found. Run: python setup.py init")
        return False

    required_keys = ["SECRET_KEY", "ADMIN_PASSWORD"]
    content = env_file.read_text()

    for key in required_keys:
        if f"{key}=" not in content:
            print_error(f"Missing {key} in .env")
            return False

        value = [line.split("=", 1)[1] for line in content.split("\n") if line.startswith(f"{key}=")]
        if value and value[0].strip():
            if value[0].strip() in ["change-me", "change-me-to-a-random-string", "12345", "super_secret_key"]:
                print_error(f"{key} is set to default value. Update .env")
                return False
            print_success(f"{key} configured")

    print_success("Configuration valid")
    return True


def init_database():
    """Initialize database."""
    print_header("Initializing database")

    try:
        from app.db import init_db
        init_db()
        print_success("Database initialized")
        return True
    except Exception as e:
        print_error(f"Database initialization failed: {e}")
        return False


def run_init():
    """Full initialization."""
    print(f"\n{Colors.BOLD}{Colors.BLUE}╔════════════════════════════════════════════════════════════╗{Colors.END}")
    print(f"{Colors.BOLD}{Colors.BLUE}║  Camera Control Dashboard — Setup Wizard                    ║{Colors.END}")
    print(f"{Colors.BOLD}{Colors.BLUE}╚════════════════════════════════════════════════════════════╝{Colors.END}")

    steps = [
        ("Creating configuration", create_env_file),
        ("Validating configuration", validate_env),
        ("Initializing database", init_database),
    ]

    for name, func in steps:
        if not func():
            print(f"\n{Colors.RED}{Colors.BOLD}Setup failed at: {name}{Colors.END}")
            return False

    print(f"\n{Colors.BOLD}{Colors.GREEN}╔════════════════════════════════════════════════════════════╗{Colors.END}")
    print(f"{Colors.BOLD}{Colors.GREEN}║  Setup complete!                                            ║{Colors.END}")
    print(f"{Colors.BOLD}{Colors.GREEN}║  Next: python main.py                                       ║{Colors.END}")
    print(f"{Colors.BOLD}{Colors.GREEN}╚════════════════════════════════════════════════════════════╝{Colors.END}\n")
    return True


def main():
    parser = argparse.ArgumentParser(
        description="Camera Control Dashboard setup utility",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python setup.py init              # First-time setup
  python setup.py validate          # Validate configuration
        """,
    )
    parser.add_argument(
        "action",
        nargs="?",
        default="init",
        choices=["init", "validate"],
        help="Action to perform (default: init)",
    )

    args = parser.parse_args()

    if args.action == "init":
        success = run_init()
    elif args.action == "validate":
        success = validate_env()

    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
