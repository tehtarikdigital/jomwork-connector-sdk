"""
JomWork Connector SDK — Worked Examples
========================================
Real-world usage patterns across the four integration surfaces.
Each example maps to a named JomWork use case from the product page.
"""

import os
import time
from jomwork_connector import JomWorkConnector


# ---------------------------------------------------------------------------
# Setup — always load credentials from environment
# ---------------------------------------------------------------------------

client = JomWorkConnector(
    workspace_url=os.environ["JOMWORK_WORKSPACE_URL"],
    api_key=os.environ["JOMWORK_API_KEY"],
)


# ---------------------------------------------------------------------------
# Example 1: Law firm precedent ingestion
# Index a clause library from a local folder of DOCX files
# ---------------------------------------------------------------------------

def example_legal_ingest():
    import pathlib

    clause_folder = pathlib.Path("./precedents")
    for doc in clause_folder.glob("*.docx"):
        result = client.ingest_file(
            file_path=doc,
            metadata={
                "title": doc.stem.replace("_", " ").title(),
                "source": "local_precedent_library",
                "department": "Legal",
                "doc_type": "contract",
                "version": "2026",
            },
            brain="internal",
            tags=["precedent", "contract", "legal"],
        )
        print(f"Ingested {doc.name} → {result['documentId']} ({result['chunkCount']} chunks)")


# ---------------------------------------------------------------------------
# Example 2: HR policy Q&A
# Staff query leave policy in Bahasa Malaysia
# ---------------------------------------------------------------------------

def example_hr_query_bm():
    answer = client.query(
        question="Berapakah kelayakan cuti tahunan untuk kakitangan yang disahkan?",
        brain="internal",
        department="HR",
        doc_types=["policy"],
        language="ms",
    )
    print("Jawapan:", answer["answer"])
    print("Keyakinan:", answer["confidence"])
    for src in answer.get("sources", []):
        print(f"  Sumber: {src['title']} — {src['source_url']}")


# ---------------------------------------------------------------------------
# Example 3: Multi-turn conversation for onboarding
# New hire asks follow-up questions in the same session
# ---------------------------------------------------------------------------

def example_onboarding_session():
    import uuid
    session = str(uuid.uuid4())

    questions = [
        "What is the probation period for new hires?",
        "What benefits am I entitled to during probation?",
        "When does my EPF contribution start?",
    ]

    for q in questions:
        answer = client.query(
            question=q,
            brain="internal",
            session_id=session,
            department="HR",
        )
        print(f"Q: {q}")
        print(f"A: {answer['answer']}\n")


# ---------------------------------------------------------------------------
# Example 4: Public brain — website chatbot ingestion
# Push approved FAQ content to the public-facing brain only
# ---------------------------------------------------------------------------

def example_public_faq_ingest():
    faqs = [
        {
            "title": "What is JomWork?",
            "content": "JomWork is a managed AI workspace that indexes your company documents and lets your team ask questions in plain language. It works with Google Drive, Confluence, Notion, and 40+ more tools.",
        },
        {
            "title": "How long does setup take?",
            "content": "Most workspaces are live within 48 hours. Our team handles the full setup — no servers, no API configuration on your end.",
        },
    ]

    for faq in faqs:
        result = client.ingest_document(
            content=faq["content"],
            metadata={
                "title": faq["title"],
                "source": "manual",
                "doc_type": "faq",
                "department": "Marketing",
            },
            brain="public",
            tags=["faq", "website"],
        )
        print(f"Public FAQ ingested: {result['documentId']}")


# ---------------------------------------------------------------------------
# Example 5: Autonomous agent — vendor contract renewal
# Agent reads Google Drive contracts and drafts emails via Gmail
# ---------------------------------------------------------------------------

def example_agent_contract_renewal():
    task = client.submit_agent_task(
        instruction=(
            "Find all vendor contracts in the 'Contracts/Active/' folder on Google Drive "
            "that have an expiry date in Q4 2026 (October to December). "
            "For each contract, extract the vendor name, contract value, and expiry date. "
            "Draft a professional renewal reminder email to each vendor in both English "
            "and Bahasa Malaysia. Save drafts to Gmail — do not send."
        ),
        connectors=["google_drive", "gmail"],
        urgency="normal",
        output_format="markdown",
    )

    print(f"Task submitted: {task['taskId']}")
    print(f"Estimated duration: {task['estimatedDuration']}s")

    # Poll until complete
    while True:
        status = client.get_task_status(task["taskId"])
        print(f"Status: {status['status']}")
        if status["status"] in ("completed", "failed"):
            break
        time.sleep(5)

    if status["status"] == "completed":
        print("\n--- Agent Output ---")
        print(status["result"]["output"])
        print(f"\nActions performed: {len(status['result']['actionsPerformed'])}")
        print(f"Sources consulted: {status['result']['sourcesConsulted']}")


# ---------------------------------------------------------------------------
# Example 6: Logistics field access — contract Q&A from mobile
# Coordinator asks about a client's delivery window on-site
# ---------------------------------------------------------------------------

def example_logistics_field_query():
    answer = client.query(
        question="What is the agreed delivery window for Bukit Raja Distribution Centre?",
        brain="internal",
        department="Operations",
        doc_types=["contract", "sop"],
        top_k=3,
    )
    print("Answer:", answer["answer"])
    print("Confidence:", answer["confidence"])
    if answer.get("sources"):
        src = answer["sources"][0]
        print(f"Source: {src['title']} ({src['source_url']})")


# ---------------------------------------------------------------------------
# Example 7: Connector health check
# Verify all connectors are syncing before a scheduled ingestion run
# ---------------------------------------------------------------------------

def example_connector_health_check():
    result = client.list_connectors()
    for connector in result["connectors"]:
        status_icon = "OK" if connector["status"] == "active" else "WARN"
        print(
            f"[{status_icon}] {connector['name']:20s} "
            f"docs={connector['documentCount']:>6,} "
            f"last_sync={connector['lastSyncedAt']}"
        )


# ---------------------------------------------------------------------------
# Example 8: Healthcare clinic — SOP ingestion + patient FAQ
# Internal SOP for staff, public FAQ for patients. Complete isolation.
# ---------------------------------------------------------------------------

def example_clinic_dual_brain():
    # Internal: clinical SOP for staff only
    client.ingest_document(
        content=(
            "For patients presenting with chronic medication needs, front desk should "
            "verify MyKad, collect the referral letter from the referring physician, "
            "and register in the clinic management system under 'Chronic Care'."
        ),
        metadata={
            "title": "Chronic Medication Patient Registration SOP",
            "source": "manual",
            "department": "Clinical Admin",
            "doc_type": "sop",
            "version": "2026-Q1",
        },
        brain="internal",
        tags=["sop", "registration", "chronic-care"],
    )

    # Public: patient-facing FAQ — completely separate brain
    client.ingest_document(
        content=(
            "Our clinic is open Monday to Friday, 8:30am to 5:00pm, and Saturday 8:30am to 1:00pm. "
            "We accept walk-ins for general consultations. For specialist referrals, please bring "
            "your referral letter and MyKad."
        ),
        metadata={
            "title": "Clinic Hours and Walk-In Policy",
            "source": "manual",
            "department": "Patient Services",
            "doc_type": "faq",
        },
        brain="public",
        tags=["faq", "hours", "patient"],
    )
    print("Dual-brain clinic ingestion complete.")


if __name__ == "__main__":
    print("=== Example 1: Legal precedent ingestion ===")
    # example_legal_ingest()

    print("\n=== Example 2: HR policy Q&A (BM) ===")
    example_hr_query_bm()

    print("\n=== Example 5: Autonomous agent — contract renewal ===")
    example_agent_contract_renewal()

    print("\n=== Example 7: Connector health check ===")
    example_connector_health_check()
