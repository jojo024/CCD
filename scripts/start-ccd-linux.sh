#!/bin/bash
# Camera Control Dashboard Startup Script (Linux/macOS)
# Usage: ./scripts/start-ccd-linux.sh

set -e

# Color output
BLUE='\033[0;34m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m' # No Color

echo -e "${BLUE}╔════════════════════════════════════════════════════════════╗${NC}"
echo -e "${BLUE}║  Camera Control Dashboard (CCD) — Linux/macOS Startup      ║${NC}"
echo -e "${BLUE}╚════════════════════════════════════════════════════════════╝${NC}"

# Check Python is installed
echo -e "\n${GREEN}[1/5] Checking Python installation...${NC}"
if ! command -v python3 &> /dev/null; then
    echo -e "      ${RED}✗ Python 3 not found. Install with:${NC}"
    echo -e "      ${RED}  macOS: brew install python@3.10${NC}"
    echo -e "      ${RED}  Linux: sudo apt install python3 python3-venv${NC}"
    exit 1
fi
PYTHON_VERSION=$(python3 --version 2>&1)
echo -e "      ${GREEN}✓ $PYTHON_VERSION${NC}"

# Check virtual environment
echo -e "\n${GREEN}[2/5] Checking virtual environment...${NC}"
VENV_PATH="./venv"
if [ ! -d "$VENV_PATH" ]; then
    echo -e "      ${YELLOW}Creating virtual environment...${NC}"
    python3 -m venv "$VENV_PATH"
    echo -e "      ${GREEN}✓ Virtual environment created${NC}"
else
    echo -e "      ${GREEN}✓ Virtual environment exists${NC}"
fi

# Activate virtual environment
echo -e "\n${GREEN}[3/5] Activating virtual environment...${NC}"
source "$VENV_PATH/bin/activate"
echo -e "      ${GREEN}✓ Virtual environment activated${NC}"

# Install dependencies
echo -e "\n${GREEN}[4/5] Installing Python dependencies...${NC}"
pip install -q -r requirements.txt
echo -e "      ${GREEN}✓ Dependencies installed${NC}"

# Check .env exists
echo -e "\n${GREEN}[5/5] Checking configuration...${NC}"
if [ ! -f ".env" ]; then
    echo -e "      ${YELLOW}⚠ .env file not found. Creating from template...${NC}"
    if [ -f ".env.example" ]; then
        cp .env.example .env
        echo -e "      ${YELLOW}ℹ Created .env file. PLEASE EDIT IT with your credentials:${NC}"
        echo -e "      ${YELLOW}  - SECRET_KEY: Change to a random string${NC}"
        echo -e "      ${YELLOW}  - ADMIN_PASSWORD: Change to your desired password${NC}"
        echo -e "      ${YELLOW}  - ALLOWED_ORIGINS: Set to your server hostname/IP${NC}"
        echo -e "      ${YELLOW}Press Enter to continue, or Ctrl+C to cancel and edit .env first${NC}"
        read -r
    else
        echo -e "      ${RED}✗ .env.example not found. Unable to create .env${NC}"
        exit 1
    fi
else
    echo -e "      ${GREEN}✓ Configuration file (.env) exists${NC}"
fi

# Start the application
echo -e "\n${GREEN}╔════════════════════════════════════════════════════════════╗${NC}"
echo -e "${GREEN}║  Starting Camera Control Dashboard                          ║${NC}"
echo -e "${GREEN}║  Open browser: http://localhost:5000                        ║${NC}"
echo -e "${GREEN}║  Press Ctrl+C to stop                                       ║${NC}"
echo -e "${GREEN}╚════════════════════════════════════════════════════════════╝${NC}"
echo ""

python main.py
