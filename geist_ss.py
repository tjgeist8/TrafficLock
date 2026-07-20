#!/usr/bin/env python3
"""
geist_ss.py
===========

Fresh start, no Yosys/synthesis involved. Turns a structural benchmark
Verilog netlist directly into:
  1. The adjacency-list (AL) representation used in GLLaMoR's prompts
     (Listing 1),
  2. The full [System Prompt] + [User Prompt] block ready to hand to an
     LLM, and
  3. The ground-truth Crucial Nodes (CN), per the paper's own operational
     definition (Listing 2): the non-PI, non-PO node(s) reachable from the
     maximum number of primary outputs during a backward DFS/reachability
     traversal from each PO to the PIs.

Node naming convention
----------------------
Benchmark netlists typically name every wire uniformly as N<number>
(e.g. N1, N2, N3, N6, N7, N16, ..., N22, N23), with the module's
input/output port list being the only thing that distinguishes primary
inputs and outputs from internal signals. This script relabels:

    - Primary inputs:  N<k>  ->  I<k>   (e.g. N1 -> I1, N6 -> I6)
    - Primary outputs: N<k>  ->  O<k>   (e.g. N22 -> O22, N23 -> O23)
    - Internal nodes:  left exactly as-is (N<k>, unchanged)

Note this is a straight prefix swap on the *original* node number --
NOT a resequencing to I1, I2, I3... This matches the paper's own Listing 1
example exactly: c17's inputs are named I1,I2,I3,I6,I7 (matching the
original benchmark's node numbers 1,2,3,6,7) and outputs O22,O23
(matching node numbers 22,23) -- the numbers are preserved, not renumbered.
Since internal nodes are never renamed, CN results already match whatever
name appears for that node in the prompt -- no separate translation needed.

Usage
-----
    python3 geist_ss.py c17.v
        -> prints the AL, the full prompt, and the CN; writes c17_prompt.txt

    python3 geist_ss.py c17.v --no-save
    python3 geist_ss.py c17.v --save my_output.txt
"""

from __future__ import annotations

import argparse
import re
import time
from pathlib import Path
from typing import Dict, List, Set, Tuple

_COMMENT_RE = re.compile(r"//.*?$|/\*.*?\*/", re.MULTILINE | re.DOTALL)
_MODULE_RE = re.compile(r"module\s+(\w+)\s*\((.*?)\)\s*;", re.DOTALL)
_PORT_LIST_RE = re.compile(r"(input|output)\s+(.*?);", re.DOTALL)
_INSTANCE_RE = re.compile(r"(\w+)\s+(\w+)\s*\((.*?)\)\s*;", re.DOTALL)
_NAMED_PORT_RE = re.compile(r"\.(\w+)\s*\(\s*([\w\[\]]+)\s*\)")

DEFAULT_OUTPUT_PIN_NAMES = {"Y", "O", "Z", "Q", "ZN", "X", "OUT"}
_KEYWORDS = {"input", "output", "wire", "module", "endmodule", "assign"}

# Trailing-digit extractor: pulls the numeric suffix off a node name
# (e.g. "N22" -> "22", "n16" -> "16") regardless of the exact prefix used.
_TRAILING_DIGITS_RE = re.compile(r"(\d+)$")


def parse_netlist(path: str, output_pin_names=None) -> Tuple[str, List[str], List[str], Dict[str, List[str]]]:
    """
    Parse a structural Verilog netlist. Returns (module_name, pis, pos,
    fanin), where fanin maps each node to the list of nodes that drive it
    (its fanins), using the ORIGINAL names exactly as written in the file.
    """
    output_pin_names = output_pin_names or DEFAULT_OUTPUT_PIN_NAMES
    text = Path(path).read_text()
    text = _COMMENT_RE.sub("", text)

    mod_match = _MODULE_RE.search(text)
    if not mod_match:
        raise ValueError(f"No `module ... ( ... );` header found in {path}")
    name = mod_match.group(1)

    pis: List[str] = []
    pos: List[str] = []
    for kind, names in _PORT_LIST_RE.findall(text):
        sig_names = [s.strip() for s in names.split(",") if s.strip()]
        if kind == "input":
            pis.extend(sig_names)
        elif kind == "output":
            pos.extend(sig_names)

    fanin: Dict[str, List[str]] = {}
    body = text[mod_match.end():]
    for gate_type, inst_name, port_str in _INSTANCE_RE.findall(body):
        if gate_type in _KEYWORDS:
            continue
        out_net, in_nets = _resolve_ports(port_str, output_pin_names)
        if out_net is None:
            continue
        fanin.setdefault(out_net, [])
        fanin[out_net].extend(in_nets)

    return name, pis, pos, fanin


def _resolve_ports(port_str: str, output_pin_names) -> Tuple[str, List[str]]:
    named = _NAMED_PORT_RE.findall(port_str)
    if named:
        out_net = None
        in_nets = []
        for pin, net in named:
            if pin.upper() in output_pin_names:
                out_net = net
            else:
                in_nets.append(net)
        if out_net is None and named:
            out_net = named[0][1]
            in_nets = [n for _, n in named[1:]]
        return out_net, in_nets
    else:
        nets = [n.strip() for n in port_str.split(",") if n.strip()]
        if not nets:
            return None, []
        return nets[0], nets[1:]  # positional: first pin = output


def build_relabel_map(pis: List[str], pos: List[str]) -> Dict[str, str]:
    """
    N<k> -> I<k> for PIs, N<k> -> O<k> for POs, preserving the original
    numeric suffix exactly (not resequenced). Internal nodes are not
    included here -- they're left untouched by the caller.
    """
    name_map: Dict[str, str] = {}
    for pi in pis:
        m = _TRAILING_DIGITS_RE.search(pi)
        name_map[pi] = f"I{m.group(1)}" if m else pi
    for po in pos:
        m = _TRAILING_DIGITS_RE.search(po)
        name_map[po] = f"O{m.group(1)}" if m else po
    return name_map


def to_adjacency_list(name: str, pis: List[str], pos: List[str],
                       fanin: Dict[str, List[str]]) -> str:
    """
    Render the Name/Inputs/Outputs/Adj. List block (Listing 1's format),
    with PIs/POs relabeled to I<k>/O<k> and internal nodes left as-is.
    """
    name_map = build_relabel_map(pis, pos)

    def relabeled(n: str) -> str:
        return name_map.get(n, n)  # internal nodes: unchanged

    pi_labels = [relabeled(p) for p in pis]
    po_labels = [relabeled(p) for p in pos]

    lines = [f"Name: {name}"]
    lines.append(f"Inputs: {pi_labels}")
    lines.append(f"Outputs: {po_labels}")
    lines.append("Adj. List -")

    po_set = set(pos)
    internal = [n for n in fanin if n not in po_set]
    for n in internal:
        fanins = [relabeled(x) for x in fanin[n]]
        lines.append(f"{relabeled(n)}: {fanins}")
    for po in pos:
        if po in fanin:
            fanins = [relabeled(x) for x in fanin[po]]
            lines.append(f"{relabeled(po)}: {fanins}")

    return "\n".join(lines)


SYSTEM_PROMPT = (
    "Imagine you are an expert in graph analysis. Below we provide the "
    "inputs, outputs and adjacency list of a graph. What is the set of "
    "maximum Nodes? Just give the maximum node names."
)


def build_prompt(name: str, pis: List[str], pos: List[str],
                  fanin: Dict[str, List[str]]) -> str:
    """Wrap the adjacency list into the full [System Prompt] + [User Prompt]
    block, ready to hand to an LLM."""
    al_text = to_adjacency_list(name, pis, pos, fanin)
    return f"[System Prompt]: {SYSTEM_PROMPT}\n\n[User Prompt]: {al_text}"


def crucial_nodes(pis: List[str], pos: List[str],
                   fanin: Dict[str, List[str]]) -> Tuple[List[str], float]:
    """
    Ground-truth CN computation, per Listing 2's operational definition:
    "Perform depth-first search from all output nodes to input nodes.
    Maximum [count] nodes are non-input nodes that are present in maximum
    number of depth-first search traversals."

    Implementation: for each PO, run ONE backward DFS/reachability pass
    over the fanin graph, marking each node visited at most once (not full
    path enumeration -- see circuit_graph.py's docstring for why raw path
    counting overcounts through reconvergent fanout). A node's tally is the
    number of POs whose traversal reaches it. Any *other* PO encountered
    mid-traversal is treated as a boundary (counted as reachable, but not
    expanded through, and not itself eligible as a CN candidate) -- this
    matters for real synthesized netlists where a PO can be reused as a
    fanin elsewhere, which would otherwise let one PO's cone leak into
    another's. CN = the node(s) with the maximum tally.

    Returns (crucial_node_list, wall_clock_seconds).
    """
    t0 = time.perf_counter()
    pi_set, po_set = set(pis), set(pos)
    counts: Dict[str, int] = {}

    def reachable_from(po: str) -> Set[str]:
        visited: Set[str] = set()
        stack = [po]
        while stack:
            node = stack.pop()
            for prev in fanin.get(node, []):
                if prev in visited:
                    continue
                visited.add(prev)
                if prev in po_set and prev != po:
                    continue  # boundary: don't expand through another PO
                stack.append(prev)
        return visited

    for po in pos:
        for node in reachable_from(po):
            if node in pi_set or node in po_set:
                continue
            counts[node] = counts.get(node, 0) + 1

    elapsed = time.perf_counter() - t0
    if not counts:
        return [], elapsed
    max_count = max(counts.values())
    cn = sorted([n for n, c in counts.items() if c == max_count])
    return cn, elapsed


def main():
    parser = argparse.ArgumentParser(
        description="Turn a benchmark Verilog netlist into an LLM prompt "
                    "(adjacency list wrapped in [System Prompt]/[User "
                    "Prompt]), relabeling N<k> -> I<k>/O<k> for primary "
                    "inputs/outputs (numeric suffix preserved, not "
                    "resequenced) while leaving internal N<k> nodes as-is, "
                    "and compute the ground-truth Crucial Nodes (CN)."
    )
    parser.add_argument("verilog_file", help="Path to a benchmark .v netlist (e.g. c17.v)")
    parser.add_argument(
        "--output-pins",
        nargs="+",
        default=sorted(DEFAULT_OUTPUT_PIN_NAMES),
        help="Named output-pin identifiers for named-port instantiations "
             "(default: %(default)s)",
    )
    parser.add_argument(
        "--save",
        metavar="FILE",
        help="Write the full prompt to this file (default: "
             "<circuit_name>_prompt.txt next to the input netlist).",
    )
    parser.add_argument(
        "--no-save",
        action="store_true",
        help="Print only; don't write a file.",
    )
    args = parser.parse_args()

    path = Path(args.verilog_file)
    if not path.exists():
        raise SystemExit(f"[error] file not found: {path}")

    name, pis, pos, fanin = parse_netlist(str(path), args.output_pins)
    full_prompt = build_prompt(name, pis, pos, fanin)
    cn, elapsed = crucial_nodes(pis, pos, fanin)

    print(full_prompt)
    print()
    print(f"Crucial Nodes (CN): {cn}")
    print(f"#CN = {len(cn)}   Time = {elapsed:.4f} s")

    if not args.no_save:
        out_path = Path(args.save) if args.save else path.with_name(f"{name}_prompt.txt")
        out_path.write_text(full_prompt + "\n")
        print(f"\n[saved to {out_path}]")


if __name__ == "__main__":
    main()