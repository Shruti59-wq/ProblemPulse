# ProblemPulse – Campus Problem Reporting & Prioritization System

## Features
- Separate Student and Admin login roles
- Role-based page access: students cannot open admin pages
- Student dashboard, problem board, reporting form and My Reports
- Students can support problems they are facing
- Priority score based on support and urgency
- Admin control center with totals, filters, detailed problem cards and locations
- Admin can update Reported / In Progress / Resolved status
- SQLite database with automatic setup and upgrade of the older project database

## Demo login
- Student: `student` / `student123`
- Admin: `admin` / `admin123`

## Run
```bash
pip install -r requirements.txt
python app.py
```
Then open `http://127.0.0.1:5000/login`

## Important
The existing `problempulse.db` is upgraded automatically if it came from the earlier version. No manual database creation is required.
