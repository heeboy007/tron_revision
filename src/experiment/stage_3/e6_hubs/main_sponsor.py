import argparse
import json
import duckdb
import pandas as pd
from pathlib import Path

from src.util.base_path import create_dir
from src.experiment.stage_3.e6_hubs.main import select_degree_cap

def sponsor_relations(transfers: pd.DataFrame, intervals: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """스폰서-수령자 관계를 만든다.

    transfers : p3 캐시 (src = 송신자, dst = 수취인, bn)
    intervals : p5 캐시 (src = 제공자, dst = 수령자, start_bn, end_bn). 잔액이 0 보다 큰 구간이다.
    송금의 송신자가 어떤 구간의 수령자이고, 송금 블록이 그 구간 안(양 끝 포함)에 있으면
    그 구간의 제공자가 그 송금의 스폰서다. 구간이 여럿이면 스폰서도 여럿이다.
    반환 : (관계 표: sponsor, recipient, n_transfers / 스폰서가 한 명이라도 있는 송금 수)
    """
    sent = transfers[["src", "bn"]].reset_index(drop=True)
    sent["transfer_no"] = sent.index                     # 송금 하나를 가리키는 번호

    con = duckdb.connect()
    con.register("sent", sent)
    con.register("intervals", intervals)
    con.execute("""
        CREATE TEMP TABLE sponsored AS
        SELECT DISTINCT i.src AS sponsor, s.src AS recipient, s.transfer_no
        FROM sent s JOIN intervals i
            ON i.dst = s.src AND s.bn BETWEEN i.start_bn AND i.end_bn
    """)
    relations = con.execute("""
        SELECT sponsor, recipient, count(*) AS n_transfers
        FROM sponsored GROUP BY sponsor, recipient ORDER BY sponsor, recipient
    """).df()
    n_sponsored_transfers = con.execute("SELECT count(DISTINCT transfer_no) FROM sponsored").fetchone()[0]
    con.close()
    return relations, int(n_sponsored_transfers)

def degree_by(relations: pd.DataFrame, node: str) -> pd.DataFrame:
    """관계 표에서 node 열('sponsor' 또는 'recipient')의 차수 = 그 노드가 가진 관계 수. 반환 : node, degree"""
    return relations.groupby(node).size().rename("degree").reset_index()

def keep_at_most(relations: pd.DataFrame, node: str, cap) -> pd.DataFrame:
    """node 의 차수가 cap 이하인 관계만 남긴다. cap 이 None 이면(가를 수 없었으면) 전부 남긴다."""
    if cap is None:
        return relations
    degree = relations.groupby(node)[node].transform("size")
    return relations[degree <= cap].reset_index(drop=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- e7: recipient cap H_R, sponsor cap H_S ---")
    parser.add_argument("-d", "--data", type=Path, help="p3 parquet (src, dst, bn) of the window")
    parser.add_argument("-i", "--intervals", type=Path, help="p5 parquet (balance intervals) of the window")
    parser.add_argument("-o", "--output", type=Path, help="output parquet: degree by sponsor (after H_R)")
    parser.add_argument("-p", "--recipients", type=Path, help="output parquet: degree by recipient")
    parser.add_argument("-r", "--relations", type=Path, help="output parquet: sponsor-recipient relations (all, with keep flags)")
    parser.add_argument("-s", "--summary", type=Path, help="output json: H_R, H_S and records")
    args = parser.parse_args()

    transfers = pd.read_parquet(args.data, columns=["src", "dst", "bn"], engine="pyarrow")
    intervals = pd.read_parquet(args.intervals, columns=["src", "dst", "start_bn", "end_bn"], engine="pyarrow")

    relations, n_sponsored_transfers = sponsor_relations(transfers, intervals)

    # 1) H_R : 수령자가 가진 스폰서 수의 상한
    recipient_table = degree_by(relations, "recipient")
    recipient_cap = select_degree_cap(recipient_table["degree"].to_numpy())
    kept = keep_at_most(relations, "recipient", recipient_cap["cap"])

    # 2) H_S : H_R 을 넘지 않는 수령자의 관계만 남긴 뒤, 스폰서가 가진 수령자 수의 상한
    sponsor_table = degree_by(kept, "sponsor")
    sponsor_cap = select_degree_cap(sponsor_table["degree"].to_numpy())
    final = keep_at_most(kept, "sponsor", sponsor_cap["cap"])

    # 관계 표에는 전부 적고, 어느 상한까지 통과했는지를 열로 남긴다
    relations["within_H_R"] = relations.set_index(["sponsor", "recipient"]).index.isin(kept.set_index(["sponsor", "recipient"]).index)
    relations["within_H_R_and_H_S"] = relations.set_index(["sponsor", "recipient"]).index.isin(final.set_index(["sponsor", "recipient"]).index)

    summary = {
        "H_R": recipient_cap["cap"],
        "H_S": sponsor_cap["cap"],
        "recipient_cap": recipient_cap,
        "sponsor_cap": sponsor_cap,
        "n_transfers": len(transfers),
        "n_sponsored_transfers": n_sponsored_transfers,
        "n_intervals": len(intervals),
        "n_relations": len(relations),
        "n_relations_within_H_R": len(kept),
        "n_relations_within_H_R_and_H_S": len(final),
    }

    create_dir(args.output.parent)
    sponsor_table.to_parquet(path=args.output, compression="zstd", engine="pyarrow")
    recipient_table.to_parquet(path=args.recipients, compression="zstd", engine="pyarrow")
    relations.to_parquet(path=args.relations, compression="zstd", engine="pyarrow")
    with open(args.summary, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=4)
    print(json.dumps(summary, indent=4))
