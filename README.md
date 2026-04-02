# Comprehensive Automation Suite

> **B.Tech Final-Year AI Project** — A production-grade, modular automation suite with a Tkinter GUI that integrates five independent automation engines into a single tabbed dashboard.

---

## 📋 Table of Contents
- [Project Overview](#project-overview)
- [Features](#features)
- [Project Structure](#project-structure)
- [Prerequisites](#prerequisites)
- [Installation](#installation)
- [Configuration](#configuration)
- [Running the Application](#running-the-application)
- [Module Reference](#module-reference)
- [Running Tests](#running-tests)
- [Screenshots](#screenshots)

---

## Project Overview

The **Comprehensive Automation Suite** brings together five automation engines under one roof:

| Module | Technology | Purpose |
|---|---|---|
| File Organizer | `watchdog` | Real-time folder monitoring & auto-sorting |
| Web Scraper | `requests`, `BeautifulSoup4`, `selenium` | Anti-detection scraping with proxy rotation |
| Email Automation | `smtplib`, `Jinja2`, `schedule` | SMTP sending, HTML templates, scheduling |
| System Monitor | `psutil` | CPU/RAM/Disk/Network tracking with alerts |
| Task Scheduler | `schedule` | Cron-like scheduler with JSON persistence |

---

## Features

### File Organizer
- Real-time watchdog monitoring (`move` / `copy` / `log_only` modes)
- 13 extension-based categories: Images, Documents, Spreadsheets, Presentations, Videos, Audio, Archives, Code, Executables, Data, Fonts, Others
- Duplicate-file resolution with `_(1)`, `_(2)` suffixes
- One-shot mode to organise existing files instantly
- CSV + JSON activity report export

### Web Scraper
- 14 rotating User-Agent strings (Chrome, Firefox, Safari, Edge, mobile)
- Proxy rotation (configure in `settings.ini`)
- Exponential back-off retries (configurable)
- `robots.txt` compliance (can be disabled)
- Per-domain cookie-session persistence
- Selenium headless fallback with webdriver-detection bypass
- CSV + JSON export of scraped data

### Email Automation
- SMTP / TLS support (Gmail, Outlook, custom SMTP)
- Three built-in Jinja2 HTML templates: **basic**, **alert**, **report**
- File attachment support
- CC / BCC support
- Automatic retry on transient SMTP failures
- Recurring email scheduling (`hourly`, `daily HH:MM`, `every:N:unit`)
- Full delivery log → CSV / JSON

### System Monitor
- CPU, RAM, Disk, Network metrics via `psutil`
- Configurable alert thresholds per metric
- Email alerts when thresholds are breached (optional)
- Alert cooldown to prevent spam (60 seconds)
- Rolling 500-sample in-memory history
- Top-5 processes by CPU displayed in GUI
- CSV + JSON report export

### Task Scheduler
- `every:N:seconds/minutes/hours/days` intervals
- `daily:HH:MM` and `weekly:WEEKDAY:HH:MM` schedules
- Tasks persist to `configs/tasks.json` across restarts
- Enable / disable / remove tasks without restarting
- **Run Now** for immediate ad-hoc execution
- Per-task run count, last-run timestamp, error tracking

---

## Project Structure

```
automation_suite/
├── main.py                      ← Entry point — launches GUI, starts services
├── config.py                    ← Typed config loader (parses settings.ini)
├── requirements.txt
│
├── configs/
│   └── settings.ini             ← Central configuration (all modules)
│
├── file_organizer/
│   └── organizer.py
├── web_scraper/
│   └── scraper.py
├── email_automation/
│   └── emailer.py
├── system_monitor/
│   └── monitor.py
├── task_scheduler/
│   └── scheduler.py
├── gui/
│   └── dashboard.py             ← 7-tab Tkinter dashboard
│
├── utils/
│   └── logger.py                ← Rotating file logger (5 MB × 5)
│
├── templates/                   ← Custom Jinja2 email templates (optional)
├── logs/                        ← Auto-created; one .log per module
├── data/
│   ├── scraped/                 ← Scraper JSON/CSV output
│   └── reports/                 ← Monitor CSV/JSON reports
│
└── tests/
    ├── test_config.py
    ├── test_file_organizer.py
    ├── test_system_monitor.py
    ├── test_task_scheduler.py
    └── test_web_scraper.py
```

---

## Prerequisites

- **Python 3.10+**
- **pip**
- (Optional) **Google Chrome + ChromeDriver** — only needed for Selenium scraping

---

## Installation

```bash
# 1. Clone / navigate to the project folder
cd automation_suite

# 2. Create a virtual environment (recommended)
python3 -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt
```

> On **Linux**, ensure `tkinter` is installed:
> ```bash
> sudo apt-get install python3-tk
> ```

---

## Configuration

All settings live in **`configs/settings.ini`**. Open it and fill in the `TODO` placeholders before using email features:

```ini
[email_automation]
sender_email    = YOUR_GMAIL@gmail.com
sender_password = YOUR_APP_PASSWORD   ; Gmail: use an App Password, not your real password
default_recipient = recipient@example.com

[file_organizer]
watch_folder  = ~/Downloads           ; folder to watch
output_folder = ~/Organized           ; where sorted files go
action        = move                  ; move | copy | log_only

[system_monitor]
cpu_threshold  = 85                   ; alert at 85% CPU
email_alerts   = False                ; set True to enable alert emails
alert_email    = alerts@example.com
```

For **Gmail**: enable 2FA → generate an [App Password](https://myaccount.google.com/apppasswords) → paste into `sender_password`.

---

## Running the Application

### Full GUI (recommended)
```bash
cd automation_suite
python main.py
```

### Run individual modules standalone
```bash
# File Organizer — watch a folder
python -m file_organizer.organizer --watch ~/Downloads --output ~/Organized --action move

# File Organizer — one-shot (organise existing files)
python -m file_organizer.organizer --once

# Web Scraper
python -m web_scraper.scraper https://example.com https://quotes.toscrape.com

# System Monitor — 30 second live view
python -m system_monitor.monitor --duration 30 --interval 3

# Task Scheduler — 20-second demo
python -m task_scheduler.scheduler --demo

# Send a test email (after filling settings.ini)
python -m email_automation.emailer --to you@example.com --subject "Test"
```

---

## Module Reference

### `FileOrganizer`
```python
from file_organizer.organizer import FileOrganizer

org = FileOrganizer(watch_folder="~/Downloads", output_folder="~/Organized", action="move")
org.start()                  # start watching (background thread)
org.organize_existing()      # one-shot organise
org.stop()
org.export_csv()             # → Organized/organizer_report.csv
org.export_json()
```

### `WebScraper`
```python
from web_scraper.scraper import WebScraper

with WebScraper() as scraper:
    result = scraper.scrape("https://example.com")
    print(result.title, len(result.links))
    scraper.export_json()
```

### `Emailer`
```python
from email_automation.emailer import Emailer

em = Emailer()
em.send(to=["you@example.com"], subject="Hello", template="basic",
        context={"name": "Ravi", "body": "This is a test."})
em.send_alert("CPU", "cpu_pct", "92%", "85%")
em.send_report("Daily Stats", headers=["Metric","Value"], rows=[["CPU","45%"]])
em.export_csv()
```

### `SystemMonitor`
```python
from system_monitor.monitor import SystemMonitor

with SystemMonitor(poll_interval=5) as mon:
    time.sleep(10)
    snap = mon.latest()
    print(snap.cpu_pct, snap.ram_pct)
    mon.export_csv()
```

### `TaskScheduler`
```python
from task_scheduler.scheduler import TaskScheduler

sched = TaskScheduler()
sched.add_task("MyJob", lambda: print("running"), "every:30:seconds")
sched.add_task("Morning", send_report, "daily:08:00")
sched.start()
```

---

## Running Tests

```bash
cd automation_suite

# Run all tests
pytest tests/ -v

# Run with coverage report
pytest tests/ --cov=. --cov-report=term-missing -v

# Run a specific module's tests
pytest tests/test_file_organizer.py -v
pytest tests/test_system_monitor.py -v
pytest tests/test_task_scheduler.py -v
pytest tests/test_web_scraper.py -v
```

---

## Screenshots
<img width="1266" height="797" alt="Screenshot 2026-04-02 at 7 41 20 AM" src="https://github.com/user-attachments/assets/1fabcdf6-576b-4f2c-a2f2-e132504afd4a" />
<img width="1256" height="796" alt="Screenshot 2026-04-02 at 7 41 09 AM" src="https://github.com/user-attachments/assets/12f6f548-195f-4d4b-9b28-a6805ebbc90d" />
<img width="1271" height="789" alt="Screenshot 2026-04-02 at 7 41 00 AM" src="https://github.com/user-attachments/assets/0251e18a-a9d9-4104-a3cf-5a6ff97a41c5" />
<img width="1256" height="794" alt="Screenshot 2026-04-02 at 7 40 50 AM" src="https://github.com/user-attachments/assets/9f3e8b56-4549-4acd-8cae-b055c0018e79" />
<img width="1261" height="795" alt="Screenshot 2026-04-02 at 7 41 30 AM" src="https://github.com/user-attachments/assets/34336a0b-c122-43ef-8deb-9a74b36f73d2" />
<img width="1273" height="791" alt="Screenshot 2026-04-02 at 7 41 39 AM" src="https://github.com/user-attachments/assets/62d8f329-7b8f-459b-b106-8fafa2b7ff5f" />
<img width="1226" height="782" alt="Screenshot 2026-04-02 at 7 42 12 AM" src="https://github.com/user-attachments/assets/e7ec8fd4-b252-4520-aba2-02a6e9d76345" />


| Tab | Description |
|---|---|
| 🏠 Home | Module status cards + live CPU/RAM/Disk gauges + quick-action buttons |
| 🗂 Organizer | Configure watch/output folders, start/stop watcher, view activity log |
| 🌐 Scraper | Enter URLs, choose engine, view results with link/image counts |
| 📧 Email | Compose email, choose template, send, view delivery log |
| 📊 Monitor | Live arc-gauge meters + top-5 processes table + alert log |
| ⏰ Scheduler | Add/enable/disable/run-now tasks in a sortable table |
| 📋 Logs | Live log file tail with auto-refresh |

---

## Tech Stack

| Layer | Libraries |
|---|---|
| GUI | `tkinter`, `ttk` |
| File Monitoring | `watchdog` |
| Web Scraping | `requests`, `beautifulsoup4`, `lxml`, `selenium` |
| Email | `smtplib` (stdlib), `Jinja2` |
| System Metrics | `psutil` |
| Scheduling | `schedule` |
| Testing | `pytest`, `pytest-cov` |
| Config | `configparser` (stdlib) |
| Logging | `logging.handlers.RotatingFileHandler` (stdlib) |

---

## Author

**Ravi Teja Konanki** — B.Tech AI Final Year Project, 2026
