#!/usr/bin/env python3
"""Compare versioned crawler runs stored by scraper.py."""

import argparse
import sqlite3
from pathlib import Path


def completed_runs(conn):
    return conn.execute(
        """SELECT id, started_at, completed_at, mode, pages_attempted,
                  pages_ok, pages_failed, links_stored
             FROM crawl_runs
            WHERE completed_at IS NOT NULL
            ORDER BY id"""
    ).fetchall()


def page_map(conn, run_id):
    return {
        row[0]: row[1:]
        for row in conn.execute(
            """SELECT url, status_code, title, final_url, error, content_hash
                 FROM page_versions WHERE run_id=?""",
            (run_id,),
        )
    }


def print_run(run):
    run_id, started, completed, mode, attempted, ok, failed, links = run
    print(
        f"run {run_id}: {mode} | {started}–{completed or 'in progress'} | "
        f"{ok}/{attempted} OK | {failed} failed | {links} links"
    )


def compare(conn, from_id, to_id):
    before = page_map(conn, from_id)
    after = page_map(conn, to_id)
    all_urls = set(before) | set(after)
    added = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    recovered = sorted(
        url for url in all_urls
        if url in before and url in after
        and before[url][0] != 200 and after[url][0] == 200
    )
    regressed = sorted(
        url for url in all_urls
        if url in before and url in after
        and before[url][0] == 200 and after[url][0] != 200
    )
    changed = sorted(
        url for url in all_urls
        if url in before and url in after
        and before[url][4] and after[url][4]
        and before[url][4] != after[url][4]
    )
    title_changes = sorted(
        url for url in all_urls
        if url in before and url in after and before[url][1] != after[url][1]
    )

    print(f"\nComparing run {from_id} → run {to_id}")
    print(f"Added URLs: {len(added)}")
    print(f"Removed URLs: {len(removed)}")
    print(f"Recovered to 200: {len(recovered)}")
    print(f"Regressed from 200: {len(regressed)}")
    print(f"Content changes: {len(changed)}")
    print(f"Title changes: {len(title_changes)}")
    if recovered:
        print("\nRecovered:")
        print("\n".join(f"  {url}" for url in recovered))
    if regressed:
        print("\nRegressed:")
        print("\n".join(f"  {url}" for url in regressed))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("db", type=Path)
    parser.add_argument("--from-run", type=int)
    parser.add_argument("--to-run", type=int)
    parser.add_argument("--list", action="store_true", help="List completed runs")
    args = parser.parse_args()

    conn = sqlite3.connect(args.db)
    runs = completed_runs(conn)
    if args.list:
        for run in runs:
            print_run(run)
        return
    if len(runs) < 2 and not (args.from_run and args.to_run):
        parser.error("at least two completed runs are required for comparison")
    from_id = args.from_run or runs[-2][0]
    to_id = args.to_run or runs[-1][0]
    compare(conn, from_id, to_id)


if __name__ == "__main__":
    main()
