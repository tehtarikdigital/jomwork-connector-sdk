"""
JomWork Connector SDK
=====================
Sample client demonstrating how external tools format and submit payloads
to a JomWork workspace for ingestion, querying, and agent task submission.

This client covers the three public-facing integration surfaces:
  1. Document ingestion  — push content into JomWork's RAG knowledge index
  2. Knowledge query     — retrieve grounded answers from the indexed brain
  3. Agent task          — submit multi-step autonomous tasks to JomWork agents
  4. Connector status    — inspect configured connector health (read-only)

What this SDK does NOT cover:
  - JomWork's internal RAG/retrieval pipeline or vector index internals
  - Embedding model or reranking configuration
  - Admin/user management endpoints
  - Brain isolation logic between Internal Brain and Public Brain

Usage:
    from jomwork_connector import JomWorkConnector

    client = JomWorkConnector(
        workspace_url="https://your-workspace.jomwork.my",
        api_key=os.environ["JOMWORK_API_KEY"],
    )

    # Ingest a document
    result = client.ingest_document(
        content="Annual leave entitlement for confirmed staff is 14 days.",
        metadata={
            "title": "HR Leave Policy 2026",
            "source": "confluence",
            "department": "HR",
            "doc_type": "policy",
        },
    )

    # Query the brain
    answer = client.query(
        question="What is the annual leave entitlement for confirmed staff?",
        brain="internal",
    )
    print(answer["answer"])
    print(answer["sources"])

    # Submit an agent task
    task = client.submit_agent_task(
        instruction="Summarise all vendor contracts expiring Q4 2026 and draft renewal emails.",
        connectors=["google_drive", "gmail"],
    )
"""

from __future__ import annotations

import hashlib
import json
import mimetypes
import os
from pathlib import Path
from typing import Any, Literal, Optional

import httpx


# ---------------------------------------------------------------------------
# Types
# ---------------------------------------------------------------------------

BrainTarget = Literal["internal", "public"]
UrgencyLevel = Literal["low", "normal", "high", "critical"]
ConnectorName = Literal[
    "google_drive", "google_docs", "google_sheets",
    "confluence", "notion", "sharepoint",
    "jira", "trello", "asana",
    "slack", "teams", "gmail", "outlook",
    "dropbox", "onedrive", "box",
    "hubspot", "salesforce",
    "zendesk", "freshdesk",
    "github", "gitlab",
]


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

class JomWorkError(Exception):
    """Base exception for JomWork connector errors."""

class JomWorkAuthError(JomWorkError):
    """Raised when authentication fails or the API key is invalid."""

class JomWorkValidationError(JomWorkError):
    """Raised when the server rejects a payload due to validation failure."""

class JomWorkRateLimitError(JomWorkError):
    """Raised when the rate limit is exceeded. Check retry_after attribute."""
    def __init__(self, message: str, retry_after: Optional[int] = None):
        super().__init__(message)
        self.retry_after = retry_after


# ---------------------------------------------------------------------------
# Main client
# ---------------------------------------------------------------------------

class JomWorkConnector:
    """
    JomWork Connector Client.

    Handles authentication, request formatting, and error handling for
    the three integration surfaces: document ingestion, knowledge querying,
    and agent task submission.

    Parameters
    ----------
    workspace_url : str
        Base URL of your JomWork workspace, e.g.
        ``https://your-org.jomwork.my``. No trailing slash.
    api_key : str
        API key issued from your JomWork admin console.
        Always load from environment — never hardcode in source.
    timeout : float
        HTTP request timeout in seconds. Defaults to 30.
    verify_ssl : bool
        Set False only for local development with self-signed certs.
    """

    API_VERSION = "v1"

    def __init__(
        self,
        workspace_url: str,
        api_key: str,
        timeout: float = 30.0,
        verify_ssl: bool = True,
    ) -> None:
        self._base = workspace_url.rstrip("/")
        self._client = httpx.Client(
            base_url=f"{self._base}/api/{self.API_VERSION}",
            headers={
                "Authorization": f"Bearer {api_key}",
                "X-JomWork-Client": "jomwork-connector-sdk/1.0.0",
                "Accept": "application/json",
            },
            timeout=timeout,
            verify=verify_ssl,
        )

    # ------------------------------------------------------------------
    # 1. Document Ingestion
    # ------------------------------------------------------------------

    def ingest_document(
        self,
        content: str,
        metadata: dict,
        brain: BrainTarget = "internal",
        language: str = "auto",
        tags: Optional[list] = None,
        overwrite: bool = False,
    ) -> dict:
        """
        Ingest plain text or pre-extracted document content into JomWork's
        knowledge index.

        Parameters
        ----------
        content : str
            Document text to index. HTML and markdown accepted; JomWork
            strips formatting before embedding.
        metadata : dict
            Metadata for this document. Recommended keys:

            - title       (str)  human-readable document name [required]
            - source      (str)  origin system, e.g. "confluence", "manual"
            - source_url  (str)  deep link back to the source record
            - author      (str)  document owner or creator
            - created_at  (str)  ISO 8601 creation date
            - updated_at  (str)  ISO 8601 last-modified date
            - department  (str)  owning department for permission scoping
            - doc_type    (str)  "policy"|"sop"|"contract"|"faq"|"report"|
                                 "template"|"other"
            - version     (str)  document version string if versioned
            - expires_at  (str)  ISO 8601 expiry for time-bound documents

        brain : {"internal", "public"}
            Target brain. "internal" is staff-only. "public" feeds the
            website chatbot — only use for approved public content.
        language : {"en", "ms", "auto"}
            Document language. "auto" lets JomWork detect. Default: "auto".
        tags : list[str], optional
            Free-form tags for filtering in the admin console.
        overwrite : bool
            Replace existing document with same source_url if True.

        Returns
        -------
        dict
            Ingestion acknowledgement::

                {
                    "documentId": "uuid",
                    "status": "queued",
                    "chunkCount": 12,
                    "brain": "internal",
                    "ingestedAt": "ISO8601",
                }
        """
        if not content or not content.strip():
            raise JomWorkValidationError("content must not be empty.")
        if "title" not in metadata:
            raise JomWorkValidationError(
                "metadata must include at least a 'title' key."
            )

        payload = {
            "content": content,
            "metadata": metadata,
            "brain": brain,
            "language": language,
            "overwrite": overwrite,
        }
        if tags:
            payload["tags"] = tags

        return self._post("/ingest/document", payload)

    def ingest_file(
        self,
        file_path,
        metadata: dict,
        brain: BrainTarget = "internal",
        tags: Optional[list] = None,
        overwrite: bool = False,
    ) -> dict:
        """
        Ingest a file (PDF, DOCX, XLSX, TXT, CSV, PPTX, MD) by uploading
        raw bytes. JomWork handles extraction, chunking, and embedding.
        Max file size: 50 MB.

        Parameters
        ----------
        file_path : str or Path
            Local path to the file.
        metadata : dict
            Same schema as ingest_document. 'title' is required.
        brain : {"internal", "public"}
            Target brain.
        tags : list[str], optional
            Free-form tags.
        overwrite : bool
            Replace existing document with same source_url if True.

        Returns
        -------
        dict
            Same acknowledgement shape as ingest_document.
        """
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {path}")

        mime_type, _ = mimetypes.guess_type(str(path))
        mime_type = mime_type or "application/octet-stream"

        checksum = hashlib.sha256(path.read_bytes()).hexdigest()
        metadata["_checksum"] = checksum
        metadata["_filename"] = path.name

        with path.open("rb") as fh:
            response = self._client.post(
                "/ingest/file",
                files={"file": (path.name, fh, mime_type)},
                data={
                    "metadata": json.dumps(metadata),
                    "brain": brain,
                    "tags": json.dumps(tags or []),
                    "overwrite": str(overwrite).lower(),
                },
            )
        return self._handle(response)

    def ingest_url(
        self,
        url: str,
        metadata: dict,
        brain: BrainTarget = "internal",
        tags: Optional[list] = None,
        selector: Optional[str] = None,
    ) -> dict:
        """
        Ingest a web page or intranet URL by having JomWork fetch and
        extract it server-side.

        Parameters
        ----------
        url : str
            URL to fetch and index. Must be publicly reachable or within
            your on-premise network boundary.
        metadata : dict
            Metadata to associate with the ingested page.
        brain : {"internal", "public"}
            Target brain.
        tags : list[str], optional
            Free-form tags.
        selector : str, optional
            CSS selector to scope extraction to a page region,
            e.g. ``"article.main-content"``. Strips nav/footer chrome.

        Returns
        -------
        dict
            Ingestion acknowledgement.
        """
        payload = {
            "url": url,
            "metadata": metadata,
            "brain": brain,
            "tags": tags or [],
        }
        if selector:
            payload["selector"] = selector

        return self._post("/ingest/url", payload)

    # ------------------------------------------------------------------
    # 2. Knowledge Query
    # ------------------------------------------------------------------

    def query(
        self,
        question: str,
        brain: BrainTarget = "internal",
        language: str = "auto",
        tags: Optional[list] = None,
        department: Optional[str] = None,
        doc_types: Optional[list] = None,
        top_k: int = 5,
        include_sources: bool = True,
        session_id: Optional[str] = None,
    ) -> dict:
        """
        Submit a natural-language question to the JomWork knowledge brain
        and receive a grounded answer with source citations.

        JomWork answers only from your indexed documents — never from
        generic AI training data. Every answer cites its sources.

        Parameters
        ----------
        question : str
            The question, in English or Bahasa Malaysia.
        brain : {"internal", "public"}
            Which brain to query. Public brain accesses only approved
            public content. Default: "internal".
        language : {"en", "ms", "auto"}
            Response language. "auto" mirrors the question's language.
        tags : list[str], optional
            Restrict retrieval to documents matching these tags.
        department : str, optional
            Restrict retrieval to documents owned by this department.
            e.g. "HR", "Legal", "Finance".
        doc_types : list[str], optional
            Restrict retrieval to these document types,
            e.g. ["policy", "sop"].
        top_k : int
            Number of source chunks to retrieve before synthesis. Range
            1-20. Default: 5.
        include_sources : bool
            Include source document metadata in the response. Default: True.
        session_id : str, optional
            Session ID for multi-turn conversational context. Supply a UUID
            per conversation to enable follow-up questions.

        Returns
        -------
        dict
            Query response::

                {
                    "answer": "Annual leave for confirmed staff is 14 days...",
                    "confidence": 0.91,
                    "language": "en",
                    "sources": [
                        {
                            "documentId": "uuid",
                            "title": "HR Leave Policy 2026",
                            "excerpt": "Confirmed staff are entitled to...",
                            "relevance": 0.94,
                            "source_url": "https://confluence.yourco.my/...",
                        }
                    ],
                    "sessionId": "uuid",
                    "queriedAt": "ISO8601",
                }
        """
        if not question or not question.strip():
            raise JomWorkValidationError("question must not be empty.")
        if not 1 <= top_k <= 20:
            raise JomWorkValidationError("top_k must be between 1 and 20.")

        payload = {
            "question": question,
            "brain": brain,
            "language": language,
            "top_k": top_k,
            "include_sources": include_sources,
        }

        filters = {}
        if tags:
            filters["tags"] = tags
        if department:
            filters["department"] = department
        if doc_types:
            filters["doc_types"] = doc_types
        if filters:
            payload["filters"] = filters
        if session_id:
            payload["session_id"] = session_id

        return self._post("/query", payload)

    # ------------------------------------------------------------------
    # 3. Agent Task Submission
    # ------------------------------------------------------------------

    def submit_agent_task(
        self,
        instruction: str,
        connectors: Optional[list] = None,
        context_documents: Optional[list] = None,
        urgency: UrgencyLevel = "normal",
        output_format: str = "markdown",
        webhook_url: Optional[str] = None,
        session_id: Optional[str] = None,
    ) -> dict:
        """
        Submit a multi-step autonomous task to JomWork's agent runtime.

        JomWork agents research, draft, summarise, and execute across
        connected platforms, grounded in your indexed company knowledge.
        Available on Growth and Enterprise plans.

        Parameters
        ----------
        instruction : str
            Natural-language task instruction. Be specific. Example:
            "Summarise all vendor contracts expiring Q4 2026 and draft a
            renewal reminder email for each vendor."
        connectors : list[ConnectorName], optional
            Connectors the agent may interact with for this task.
            If omitted, the agent uses only the indexed brain (read-only).
            Connectors must be configured in your workspace.
        context_documents : list[str], optional
            DocumentIds from prior ingestion to explicitly include as
            context for this task.
        urgency : {"low", "normal", "high", "critical"}
            Queue priority. "critical" triggers immediate processing.
        output_format : {"text", "markdown", "json"}
            Preferred output format for the agent's final response.
        webhook_url : str, optional
            URL for JomWork to POST the completed result to. If omitted,
            poll get_task_status() to retrieve the result.
        session_id : str, optional
            Session ID to carry prior conversational context into the task.

        Returns
        -------
        dict
            Task acknowledgement::

                {
                    "taskId": "uuid",
                    "status": "queued",
                    "estimatedDuration": 45,
                    "submittedAt": "ISO8601",
                }
        """
        if not instruction or not instruction.strip():
            raise JomWorkValidationError("instruction must not be empty.")

        payload = {
            "instruction": instruction,
            "urgency": urgency,
            "output_format": output_format,
        }
        if connectors:
            payload["connectors"] = connectors
        if context_documents:
            payload["context_documents"] = context_documents
        if webhook_url:
            payload["webhook_url"] = webhook_url
        if session_id:
            payload["session_id"] = session_id

        return self._post("/agents/tasks", payload)

    def get_task_status(self, task_id: str) -> dict:
        """
        Poll the status and result of a submitted agent task.

        Parameters
        ----------
        task_id : str
            The task ID returned by submit_agent_task.

        Returns
        -------
        dict
            Task status and result when complete::

                {
                    "taskId": "uuid",
                    "status": "completed",
                    "result": {
                        "output": "## Vendor Contract Renewal Summary...",
                        "format": "markdown",
                        "actionsPerformed": [
                            {
                                "connector": "google_drive",
                                "action": "read",
                                "resource": "Contracts/",
                            }
                        ],
                        "sourcesConsulted": 8,
                    },
                    "completedAt": "ISO8601",
                    "durationSeconds": 38,
                }
        """
        response = self._client.get(f"/agents/tasks/{task_id}")
        return self._handle(response)

    # ------------------------------------------------------------------
    # 4. Connector Status (read-only)
    # ------------------------------------------------------------------

    def list_connectors(self) -> dict:
        """
        Return all connectors configured and active in this workspace.

        Returns
        -------
        dict
            ::

                {
                    "connectors": [
                        {
                            "name": "google_drive",
                            "status": "active",
                            "lastSyncedAt": "ISO8601",
                            "documentCount": 1842,
                        }
                    ]
                }
        """
        response = self._client.get("/connectors")
        return self._handle(response)

    def get_connector_status(self, connector: str) -> dict:
        """
        Return sync status and health of a specific connector.

        Parameters
        ----------
        connector : str
            Connector name, e.g. "confluence", "google_drive".
        """
        response = self._client.get(f"/connectors/{connector}")
        return self._handle(response)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _post(self, path: str, payload: dict) -> dict:
        response = self._client.post(path, json=payload)
        return self._handle(response)

    def _handle(self, response: httpx.Response) -> dict:
        if response.status_code in (200, 201, 202):
            return response.json()
        if response.status_code == 401:
            raise JomWorkAuthError(
                "Authentication failed. Check your API key."
            )
        if response.status_code == 422:
            detail = response.json().get("detail", response.text)
            raise JomWorkValidationError(f"Validation error: {detail}")
        if response.status_code == 429:
            retry_after = int(response.headers.get("Retry-After", 60))
            raise JomWorkRateLimitError(
                f"Rate limit exceeded. Retry after {retry_after}s.",
                retry_after=retry_after,
            )
        response.raise_for_status()
        return response.json()

    def close(self) -> None:
        """Close the underlying HTTP client."""
        self._client.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
