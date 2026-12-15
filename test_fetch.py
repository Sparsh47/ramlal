"""Run python test_fetch.py URL to diagnose a supported board's real fetch path."""
import sys

from config.tinyfish_client import fetch_job_details

if __name__ == "__main__":
    url = sys.argv[1] if len(sys.argv) > 1 else (
        "https://jobs.lever.co/teramind/7ef9a4f0-ed78-42bf-afca-61266c7b1043"
    )
    result = fetch_job_details(url)
    if not result["fetch_success"]:
        sys.exit("No full description available. Check the listing URL and board access.")
    print(result["content"][:500])
