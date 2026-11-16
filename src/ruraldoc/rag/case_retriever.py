"""Small, auditable BM25 index for offline case-retrieval experiments.

Only ``input_text`` is indexed. Outcomes and full evidence remain separate.
This module has no clinical workflow, database, or external API side effects.
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict


def tokens(text: str) -> list[str]:
    result = []
    for word in re.findall(r"[a-z0-9_]+|[\u4e00-\u9fff]+", text.lower()):
        if re.fullmatch(r"[\u4e00-\u9fff]+", word):
            result.extend(word[i:i + 2] for i in range(len(word) - 1))
            if len(word) == 1:
                result.append(word)
        else:
            result.append(word)
    return result


def normalized(text: str) -> str:
    return re.sub(r"\W+", "", text.casefold())


class CaseRetriever:
    def __init__(self, records: list[dict], k1: float = 1.2, b: float = 0.75):
        self.records = records
        self.k1, self.b = k1, b
        self.postings = defaultdict(list)
        self.lengths = []
        self.normalized_inputs = []
        ids = [record["id"] for record in records]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate case IDs")
        for index, record in enumerate(records):
            counts = Counter(tokens(record["input_text"]))
            self.lengths.append(sum(counts.values()))
            self.normalized_inputs.append(normalized(record["input_text"]))
            for word, count in counts.items():
                self.postings[word].append((index, count))
        self.average = sum(self.lengths) / max(1, len(records)) or 1.0

    def search(self, query: str, limit: int = 3, *, exclude_groups=(), exclude_ids=()) -> list[dict]:
        excluded_groups, excluded_ids = set(exclude_groups), set(exclude_ids)
        scores = defaultdict(float)
        n = len(self.records)
        for word in set(tokens(query)):
            posting = self.postings.get(word, ())
            idf = math.log(1 + (n - len(posting) + .5) / (len(posting) + .5))
            for index, frequency in posting:
                denominator = frequency + self.k1 * (1 - self.b + self.b * self.lengths[index] / self.average)
                scores[index] += idf * frequency * (self.k1 + 1) / denominator
        query_key = normalized(query)
        ranked = sorted(scores, key=lambda i: (-scores[i], self.records[i]["id"]))
        answer = []
        seen_groups = set()
        for index in ranked:
            record = self.records[index]
            group = record.get("group_id", record["id"])
            if group in excluded_groups or record["id"] in excluded_ids or group in seen_groups:
                continue
            if query_key == self.normalized_inputs[index]:
                continue
            answer.append({**record, "retrieval_score": scores[index]})
            seen_groups.add(group)
            if len(answer) >= limit:
                break
        return answer
