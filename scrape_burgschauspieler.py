#!/usr/bin/env python
"""
Scrape Burgschauspieler from Wikipedia and enrich with
Wikidata IDs and GND numbers.
"""

import csv
import time
from typing import Dict, List, Optional

import requests

# Wikipedia API endpoints
WIKI_API = "https://de.wikipedia.org/w/api.php"
WIKIDATA_API = "https://www.wikidata.org/w/api.php"

# User agent for API requests
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (compatible; BurgtheatrBot/1.0; "
        "+https://github.com/arthur-schnitzler)"
    )
}


def get_category_members(category: str = "Burgschauspieler") -> List[str]:
    """Fetch all members of a Wikipedia category."""
    members = []
    continue_token = ""

    print(f"Fetching category members for '{category}'...")

    while True:
        params = {
            "action": "query",
            "list": "categorymembers",
            "cmtitle": f"Kategorie:{category}",
            "cmlimit": "500",
            "cmtype": "page",
            "format": "json",
            "cmsort": "timestamp",
        }

        if continue_token:
            params["cmcontinue"] = continue_token

        response = requests.get(WIKI_API, params=params, timeout=10,
                                headers=HEADERS)
        data = response.json()

        # Extract page titles
        if "query" in data and "categorymembers" in data["query"]:
            for item in data["query"]["categorymembers"]:
                members.append(item["title"])

        # Check if there are more pages
        if "continue" in data:
            continue_token = data["continue"]["cmcontinue"]
        else:
            break

    print(f"Found {len(members)} members")
    return members


def get_wikidata_id_from_wikipedia(page_title: str) -> Optional[str]:
    """Get Wikidata ID from a German Wikipedia page."""
    params = {
        "action": "query",
        "titles": page_title,
        "prop": "pageprops",  # Fixed: prop not props
        "format": "json",
    }

    response = requests.get(WIKI_API, params=params, timeout=10,
                            headers=HEADERS)
    data = response.json()

    if "query" in data and "pages" in data["query"]:
        for page_id, page_data in data["query"]["pages"].items():
            pageprops = page_data.get("pageprops", {})
            if "wikibase_item" in pageprops:
                return pageprops["wikibase_item"]

    return None


def get_gnd_from_wikidata(wikidata_id: str) -> Optional[str]:
    """Get GND number from Wikidata."""
    params = {
        "action": "wbgetentities",
        "ids": wikidata_id,
        "props": "claims",
        "format": "json",
    }

    response = requests.get(WIKIDATA_API, params=params, timeout=10,
                            headers=HEADERS)
    data = response.json()

    if "entities" in data and wikidata_id in data["entities"]:
        entity = data["entities"][wikidata_id]
        claims = entity.get("claims", {})
        if "P227" in claims:  # P227 is GND ID property
            claim = claims["P227"][0]
            if "mainsnak" in claim and "datavalue" in claim["mainsnak"]:
                return claim["mainsnak"]["datavalue"]["value"]

    return None


def enrich_person(person_name: str) -> Dict[str, Optional[str]]:
    """Enrich a person with Wikidata ID and GND number."""
    result = {
        "name": person_name,
        "wikidata_id": None,
        "gnd": None,
    }

    print(f"Processing: {person_name}...", end=" ")

    try:
        # Get Wikidata ID from Wikipedia
        wikidata_id = get_wikidata_id_from_wikipedia(person_name)
        if wikidata_id:
            result["wikidata_id"] = wikidata_id

            # Get GND from Wikidata
            gnd = get_gnd_from_wikidata(wikidata_id)
            if gnd:
                result["gnd"] = gnd

            print(f"✓ (Q{wikidata_id.replace('Q', '')}, GND: {gnd or 'N/A'})")
        else:
            print("✗ (no Wikidata ID found)")

        # Be nice to the APIs
        time.sleep(0.5)

    except Exception as e:
        print(f"✗ (Error: {e})")

    return result


def save_results(results: List[Dict],
                 output_file: str = "burgschauspieler_with_ids.csv"):
    """Save results to CSV file."""
    with open(output_file, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["name", "wikidata_id", "gnd"])
        writer.writeheader()
        writer.writerows(results)

    print(f"\nResults saved to {output_file}")


def main():
    """Main function."""
    # Get all Burgschauspieler
    members = get_category_members("Burgschauspieler")

    # Enrich each person
    results = []
    for i, member in enumerate(members, 1):
        print(f"[{i}/{len(members)}]", end=" ")
        result = enrich_person(member)
        results.append(result)

    # Save results
    save_results(results)

    # Print summary
    with_wikidata = sum(1 for r in results if r["wikidata_id"])
    with_gnd = sum(1 for r in results if r["gnd"])

    print("\nSummary:")
    print(f"  Total: {len(results)}")
    print(f"  With Wikidata ID: {with_wikidata}")
    print(f"  With GND number: {with_gnd}")


if __name__ == "__main__":
    main()
