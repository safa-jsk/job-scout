"""Corporate Scout: entry-level (0–2 yrs) CSE-graduate jobs at Dhaka companies,
read from the companies' own careers pages and applicant-tracking systems."""
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36 JobScout/1.0")
PRODUCT_TOKEN = "JobScout"   # matched against robots.txt User-agent lines

CATEGORIES = ("software", "telecom", "isp", "fintech", "ecommerce", "bank", "conglomerate",
              "fmcg", "pharma", "other")
ATS_VALUES = ("lever", "greenhouse", "workable", "smartrecruiters", "recruitee", "workday",
              "personio", "bamboohr", "breezy", "teamtailor", "html", "bdjobs", "unknown")
COMPANY_COLUMNS = ["name", "category", "homepage", "careers_url", "ats", "ats_id",
                   "dhaka_office", "notes", "verified_on"]
