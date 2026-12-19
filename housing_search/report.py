from housing_search.search import METHODS


def percent(rate):
    mean, low, high = rate["mean"], rate["low"], rate["high"]
    spread = f" ({low * 100:.0f}-{high * 100:.0f})" if abs(high - low) > 1e-9 else ""
    return f"{mean * 100:.0f}%{spread}"


def split_table(name, block):
    first = next(iter(block["methods"].values()))
    heads = [
        "Method",
        f"Page in top 1 (of {first['single_group']} one-page questions)",
        f"Page in top 5 (of {first['answerable']} answerable)",
        f"Answer cites the expected page (of {first['answerable']})",
        f"Key phrase in answer (of {first['with_key_phrase']})",
        f"Correct refusals (of {first['refusal_expected']})",
        f"Wrong refusals (of {first['answerable']})",
    ]
    lines = ["| " + " | ".join(heads) + " |", "|" + "---|" * len(heads)]
    for method in METHODS:
        row = block["methods"][method]
        cells = [method, f"{row['hit1']}/{row['single_group']}", f"{row['hit5']}/{row['answerable']}",
                 percent(row["cites_expected"]), percent(row["key_phrase"]),
                 percent(row["correct_refusal"]), percent(row["wrong_refusal"])]
        lines.append("| " + " | ".join(cells) + " |")
    return f"{name} questions: {block['questions']}\n\n" + "\n".join(lines)


def cost_lines(summary):
    lines = []
    for method in METHODS:
        row = summary["all"]["methods"][method]
        lines.append(f"| {method} | {row['seconds_per_answer']} s | ${row['dollars_per_answer']:.5f} | {row['unfinished']} |")
    head = "| Method | Seconds per answer | Dollars per answer | Unfinished answers |\n|---|---|---|---|"
    return head + "\n" + "\n".join(lines)


def results_table(results):
    summary = results["summary"]
    parts = [split_table("Test", summary["test"]), split_table("Dev", summary["dev"]), cost_lines(summary)]
    return "\n\n".join(parts)
