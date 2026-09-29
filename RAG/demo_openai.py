import os
import re
import warnings

import config
from atlassian import ConfluenceV2
from bs4 import BeautifulSoup
from langchain_chroma import Chroma
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_openai import ChatOpenAI
from langchain_text_splitters import RecursiveCharacterTextSplitter

warnings.filterwarnings(
    "ignore",
    message="V1 methods are deprecated in ConfluenceCloud",
)

COLLECTION_NAME = "confluence_rag_openai"
PERSIST_DIR = "./vector_dbs/confluence_openai"

SYSTEM_PROMPT = """You are answering from a Confluence runbook provided as CONTEXT.

RULES:
1. Use ONLY the CONTEXT. It is the full page.
2. Follow-up questions refer to the same page (e.g. "post validation" = section 9. Post-Upgrade Validation).
3. Quote the actual commands and steps from CONTEXT. Do not invent extras.
4. If the page has no related section, say EXACTLY:
   "I don't know based on the provided Confluence data."
5. Respond clearly, using the page's section numbers when helpful."""


def fetch_confluence_page(page_id):
    confluence = ConfluenceV2(
        url=config.CONFLUENCE_URL,
        username=config.CONFLUENCE_USERNAME,
        password=config.CONFLUENCE_API_TOKEN,
        cloud=True,
    )
    page = confluence.get_page_by_id(page_id, body_format="storage")
    title = page["title"]
    body = page.get("body") or {}
    storage = body.get("storage") or {}
    html = storage.get("value") if isinstance(storage, dict) else None
    if not html:
        raise RuntimeError(f"Page {page_id} had no storage body: {list(body.keys())}")
    return title, html


CODE_MACRO_RE = re.compile(
    r'<ac:structured-macro[^>]*ac:name="code"[\s\S]*?'
    r"<ac:plain-text-body><!\[CDATA\[([\s\S]*?)\]\]></ac:plain-text-body>"
    r"[\s\S]*?</ac:structured-macro>",
    re.IGNORECASE,
)


def clean_html(html_content):
    """Turn Confluence storage HTML into readable text, keeping code macros.

    Code lives in CDATA. A normal HTML parser treats placeholders such as
    ``<cluster-name>`` as tags and deletes the commands, so macros are
    extracted before BeautifulSoup runs.
    """

    def _replace_code(match):
        code = match.group(1).strip()
        escaped = (
            code.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        )
        return f"\n<pre>{escaped}</pre>\n"

    html = CODE_MACRO_RE.sub(_replace_code, html_content)
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.find_all(["ac:structured-macro", "ac:parameter", "ac:image"]):
        tag.decompose()

    text = soup.get_text(separator="\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def create_chunks(text):
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=1500,
        chunk_overlap=250,
    )
    return splitter.split_text(text)


def create_vector_db(chunks):
    os.makedirs(PERSIST_DIR, exist_ok=True)
    embedder = HuggingFaceEmbeddings(
        model="sentence-transformers/all-mpnet-base-v2",
    )

    existing = Chroma(
        collection_name=COLLECTION_NAME,
        persist_directory=PERSIST_DIR,
        embedding_function=embedder,
    )
    try:
        existing.delete_collection()
    except Exception:
        pass

    db = Chroma.from_texts(
        texts=chunks,
        embedding=embedder,
        collection_name=COLLECTION_NAME,
        persist_directory=PERSIST_DIR,
    )
    print(f"Database saved to: {PERSIST_DIR} ({len(chunks)} chunks)")
    return db


def main():
    print(f"Connecting to: {config.CONFLUENCE_URL}")
    print(f"Fetching page ID: {config.PAGE_ID}")

    try:
        title, html = fetch_confluence_page(config.PAGE_ID)
        print(f"Loaded: {title}")
    except Exception as e:
        print("Error:", e)
        return

    page_text = clean_html(html)
    if not page_text:
        print("Error: page body was empty after cleaning HTML")
        return

    chunks = create_chunks(page_text)
    print(f"Indexed {len(chunks)} chunks ({len(page_text)} characters)")
    create_vector_db(chunks)

    llm = ChatOpenAI(
        model="gpt-4o-mini",
        api_key=config.OPENAI_API_KEY,
        temperature=0,
    )

    print("\nSystem ready! Ask anything about your Confluence page.")
    prior_questions = []

    while True:
        query = input("Question (or 'q' to quit): ").strip()
        if query.lower() == "q":
            break
        if not query:
            continue

        history = ""
        if prior_questions:
            history = "Earlier questions in this chat:\n" + "\n".join(
                f"- {q}" for q in prior_questions[-4:]
            )

        answer = llm.invoke(
            [
                SystemMessage(content=SYSTEM_PROMPT),
                HumanMessage(
                    content=(
                        f"PAGE TITLE: {title}\n\n"
                        f"CONTEXT:\n{page_text}\n\n"
                        f"{history}\n\n"
                        f"QUESTION:\n{query}\n\n"
                        "ANSWER:"
                    )
                ),
            ]
        )
        print("\nAnswer:", answer.content, "\n")
        prior_questions.append(query)


if __name__ == "__main__":
    main()
