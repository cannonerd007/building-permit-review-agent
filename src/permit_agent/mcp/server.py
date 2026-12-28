"""Native Model Context Protocol (MCP) JSON-RPC 2.0 Server (`permit-mcp`).

Exposes deterministic municipal building permit compliance, multi-city ADU simulation,
Hybrid RAG municipal code search, Seattle 311 triage, and RCW 42.56 Public Records
redaction as standard MCP tools over newline-delimited JSON-RPC 2.0 (`stdio`).

Compatible with Claude Code, Antigravity, Cursor, and any MCP 2024-11-05+ client:
    {
      "mcpServers": {
        "building-permit-agent": {
          "command": "uv",
          "args": ["run", "--directory", "/path/to/repo", "permit-mcp"]
        }
      }
    }
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any

from permit_agent.agent.orchestrator import PermitReviewOrchestrator
from permit_agent.cityhall.public_records import (
    CandidateRecordDoc,
    PublicRecordsCopilot,
    PublicRecordsRequest,
)
from permit_agent.cityhall.triage_311 import Citizen311Request, Service311TriageAgent
from permit_agent.code_pack import CodePack, discover_code_packs
from permit_agent.compiler.ordinance_compiler import (
    OrdinanceCodePackCompiler,
    OrdinanceCompileRequest,
)
from permit_agent.gis.seattle_gis import SeattleGISClient
from permit_agent.precheck.simulator import PermitWhatIfSimulator, WhatIfSimulationInput
from permit_agent.rag.retriever import HybridCodeRetriever
from permit_agent.security import MAX_PDF_UPLOAD_BYTES

MCP_PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "building-permit-review-agent"
SERVER_VERSION = "6.0.0"


class PermitMCPServer:
    """Dependency-free MCP JSON-RPC 2.0 protocol handler for City Hall & Permit tools."""

    def __init__(self, code_packs: dict[str, CodePack] | None = None) -> None:
        self.code_packs = code_packs or discover_code_packs()
        self.simulator = PermitWhatIfSimulator(code_packs=self.code_packs)
        self.retrievers: dict[str, HybridCodeRetriever] = {
            pack_id: HybridCodeRetriever(pack) for pack_id, pack in self.code_packs.items()
        }
        self.gis_client = SeattleGISClient()
        cityhall_pack = self.code_packs.get("seattle_wa_cityhall_v2")
        self.triage_311 = Service311TriageAgent(code_pack=cityhall_pack)
        self.pra_copilot = PublicRecordsCopilot(code_pack=cityhall_pack)
        self.ordinance_compiler = OrdinanceCodePackCompiler()

    def tool_definitions(self) -> list[dict[str, Any]]:
        pack_ids = sorted(self.code_packs.keys())
        permit_pack_ids = sorted(
            k for k, p in self.code_packs.items() if p.manifest.permit_type != "cityhall_311_pra"
        )
        return [
            {
                "name": "list_code_packs",
                "description": (
                    "List all installed pluggable municipal Code Packs (jurisdictions, permit types, "
                    "supported zoning districts, rule counts, and effective dates)."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {},
                },
            },
            {
                "name": "search_municipal_code",
                "description": (
                    "Search verified municipal zoning/building code sections using Hybrid BM25 + "
                    "subword vector Reciprocal Rank Fusion (RRF) with strict legal section citations."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "code_pack_id": {
                            "type": "string",
                            "enum": pack_ids,
                            "default": "seattle_wa_dadu_2026",
                            "description": "Target jurisdiction Code Pack ID.",
                        },
                        "query": {
                            "type": "string",
                            "description": "Search query (e.g. 'rear yard setback alley exception' or '800 sq ft state exemption').",
                        },
                        "top_k": {
                            "type": "integer",
                            "default": 4,
                            "minimum": 1,
                            "maximum": 10,
                        },
                    },
                    "required": ["query"],
                },
            },
            {
                "name": "simulate_permit_compliance",
                "description": (
                    "Run deterministic Python zoning & building code compliance checks (zero LLM math) "
                    "on proposed architectural dimensions and draft a citation-grounded pre-check report."
                ),
                "inputSchema": WhatIfSimulationInput.model_json_schema(),
            },
            {
                "name": "compare_adu_jurisdictions",
                "description": (
                    "Compare the exact same proposed Detached ADU dimensions side-by-side across "
                    "multiple city jurisdictions (e.g. Seattle, WA vs. San Jose, CA)."
                ),
                "inputSchema": WhatIfSimulationInput.model_json_schema(),
            },
            {
                "name": "review_permit_pdf",
                "description": (
                    "Run the full Plan-Act-Observe multimodal PDF review pipeline (sheet classification, "
                    "vector + zoomed crop extraction, optional live Seattle GIS parcel lookup, deterministic "
                    "rule engine, and Correction Letter generation) on a local PDF plan set."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "pdf_path": {
                            "type": "string",
                            "description": "Absolute or relative path to the architectural PDF plan set.",
                        },
                        "code_pack_id": {
                            "type": "string",
                            "enum": permit_pack_ids,
                            "default": "seattle_wa_dadu_2026",
                        },
                        "site_address": {
                            "type": "string",
                            "description": "Optional street address for live Seattle GIS parcel lookup.",
                        },
                        "lookup_live_gis": {
                            "type": "boolean",
                            "default": False,
                        },
                    },
                    "required": ["pdf_path"],
                },
            },
            {
                "name": "triage_311_request",
                "description": (
                    "Classify and route a citizen 311 service request to the responsible municipal "
                    "department with priority tier, SLA target hours, and life-safety escalation check."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "description": {"type": "string"},
                        "location_address": {"type": "string"},
                        "reporter_name": {"type": "string", "default": "Resident"},
                    },
                    "required": ["description", "location_address"],
                },
            },
            {
                "name": "redact_public_record_pra",
                "description": (
                    "Redact statutory PII under the Washington Public Records Act (RCW 42.56), "
                    "preserve official government employee emails, generate an itemized Exemption Log, "
                    "and flag Attorney-Client Privilege or Commercial List legal holds."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "requester_name": {"type": "string"},
                        "request_text": {"type": "string"},
                        "document_title": {"type": "string", "default": "Agency Record"},
                        "document_text": {"type": "string"},
                        "declared_commercial_purpose": {"type": "boolean", "default": False},
                    },
                    "required": ["requester_name", "request_text", "document_text"],
                },
            },
            {
                "name": "compile_municipal_ordinance",
                "description": (
                    "Compile raw municipal zoning ordinance text into a schema-validated, "
                    "100%-citation-grounded CodePack (manifest.json, rules.json, corpus Markdown) "
                    "and run an automated compliance smoke test."
                ),
                "inputSchema": OrdinanceCompileRequest.model_json_schema(),
            },
        ]

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        args = arguments or {}
        if name == "list_code_packs":
            return {
                "count": len(self.code_packs),
                "code_packs": [p.manifest.model_dump() for p in self.code_packs.values()],
            }

        if name == "search_municipal_code":
            pack_id = str(args.get("code_pack_id", "seattle_wa_dadu_2026"))
            query = str(args.get("query", "")).strip()
            if not query:
                raise ValueError("'query' must be non-empty.")
            if pack_id not in self.retrievers:
                raise KeyError(f"Unknown code_pack_id '{pack_id}'.")
            top_k = max(1, min(int(args.get("top_k", 4)), 10))
            hits = self.retrievers[pack_id].search(query, top_k=top_k)
            return {
                "code_pack_id": pack_id,
                "query": query,
                "results": [
                    {
                        "section_id": h.section_id,
                        "title": h.title,
                        "excerpt": h.body,
                        "corpus_file": h.corpus_file,
                        "rrf_score": round(h.rrf_score, 4),
                        "associated_rule_ids": list(h.associated_rule_ids),
                    }
                    for h in hits
                ],
            }

        if name == "simulate_permit_compliance":
            sim_in = WhatIfSimulationInput.model_validate(args)
            return self.simulator.simulate(sim_in).model_dump()

        if name == "compare_adu_jurisdictions":
            sim_in = WhatIfSimulationInput.model_validate(args)
            comps = self.simulator.compare_across_adu_jurisdictions(sim_in)
            return {
                "count": len(comps),
                "comparisons": [c.model_dump() for c in comps],
            }

        if name == "review_permit_pdf":
            raw_path = str(args.get("pdf_path", "")).strip()
            if not raw_path:
                raise ValueError("'pdf_path' must be non-empty.")
            pdf_path = Path(raw_path).expanduser().resolve()
            if not pdf_path.exists() or not pdf_path.is_file():
                raise FileNotFoundError(f"PDF plan set file not found: {pdf_path}")
            if pdf_path.suffix.lower() != ".pdf":
                raise ValueError(f"Refusing non-PDF file extension: '{pdf_path.suffix}'")
            size_bytes = pdf_path.stat().st_size
            if size_bytes > MAX_PDF_UPLOAD_BYTES:
                raise ValueError(
                    f"PDF file size ({size_bytes} bytes) exceeds {MAX_PDF_UPLOAD_BYTES // (1024 * 1024)} MB limit."
                )
            with pdf_path.open("rb") as fh:
                if fh.read(4) != b"%PDF":
                    raise ValueError("Target file does not start with a valid %PDF header.")
            pack_id = str(args.get("code_pack_id", "seattle_wa_dadu_2026"))
            if pack_id not in self.code_packs:
                raise KeyError(f"Unknown code_pack_id '{pack_id}'.")
            pack = self.code_packs[pack_id]
            orch = PermitReviewOrchestrator(code_pack=pack, gis_client=self.gis_client)
            site_addr = args.get("site_address")
            use_gis = bool(args.get("lookup_live_gis", False) or site_addr)
            art = orch.review_application(
                pdf_path=pdf_path,
                site_address=site_addr,
                application_id="MCP-REVIEW",
                lookup_live_gis=use_gis,
            )
            return art.review_output.model_dump()

        if name == "triage_311_request":
            req = Citizen311Request(
                request_id="MCP-311",
                description=str(args["description"]),
                location_address=str(args["location_address"]),
                reporter_name=str(args.get("reporter_name", "Resident")),
            )
            return self.triage_311.triage_request(req).model_dump()

        if name == "redact_public_record_pra":
            pra_req = PublicRecordsRequest(
                request_id="MCP-PRA",
                requester_name=str(args["requester_name"]),
                request_text=str(args["request_text"]),
                declared_commercial_purpose=bool(args.get("declared_commercial_purpose", False)),
                received_date=datetime.now(timezone.utc).date().isoformat(),
                documents=[
                    CandidateRecordDoc(
                        doc_id="DOC-MCP-1",
                        title=str(args.get("document_title", "Agency Record")),
                        raw_text=str(args["document_text"]),
                    )
                ],
            )
            return self.pra_copilot.process_request(pra_req).model_dump()

        if name == "compile_municipal_ordinance":
            comp_req = OrdinanceCompileRequest.model_validate(args)
            return self.ordinance_compiler.compile(comp_req).model_dump()

        raise KeyError(f"Unknown MCP tool '{name}'.")

    def handle_jsonrpc_message(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        """Process a single JSON-RPC 2.0 request/notification dict."""
        method = msg.get("method")
        msg_id = msg.get("id")
        params = msg.get("params") or {}

        # JSON-RPC notifications have no "id" and expect no response
        if msg_id is None:
            return None

        if method == "initialize":
            client_proto = params.get("protocolVersion") or MCP_PROTOCOL_VERSION
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "protocolVersion": client_proto,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {
                        "name": SERVER_NAME,
                        "version": SERVER_VERSION,
                    },
                },
            }

        if method == "ping":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {}}

        if method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {"tools": self.tool_definitions()},
            }

        if method == "tools/call":
            tool_name = str(params.get("name", ""))
            tool_args = params.get("arguments") or {}
            try:
                payload = self.call_tool(tool_name, tool_args)
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps(payload, indent=2),
                            }
                        ],
                        "isError": False,
                    },
                }
            except Exception as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {
                        "content": [
                            {
                                "type": "text",
                                "text": f"Tool execution error ({type(exc).__name__}): {exc}",
                            }
                        ],
                        "isError": True,
                    },
                }

        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {
                "code": -32601,
                "message": f"Method not found: {method}",
            },
        }


def run_stdio_server() -> None:
    """Run the MCP JSON-RPC 2.0 server over stdin/stdout."""
    server = PermitMCPServer()
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            err_resp = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
            sys.stdout.write(json.dumps(err_resp) + "\n")
            sys.stdout.flush()
            continue

        resp = server.handle_jsonrpc_message(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    run_stdio_server()
