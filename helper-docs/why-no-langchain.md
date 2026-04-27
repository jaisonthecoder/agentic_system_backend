Why Our App Doesn't Use It
Our app built the same things from scratch, better for our use case:

LangChain feature	What we use instead	Why ours is better
Agent loop	Custom AutonomousAgent	Full control, no hidden magic
LLM calls	LiteLLM	100+ models, one interface, no LangChain lock-in
Structured output	Instructor	Pydantic-validated, more reliable than LangChain parsers
Stateful graphs	LangGraph	LangChain's own spinoff — better than LangChain agents
Memory	mem0ai	Semantic search across sessions, persistent
Tool/skill system	Custom @skill registry	Typed schemas, MCP-compatible, store/install system
When LangChain IS the Right Choice
Use case	Use LangChain?
RAG over documents (PDFs, wikis, DBs)	✅ Yes — its best feature
Quick prototype with OpenAI	✅ Yes — fast to get started
Simple Q&A chatbot	✅ Yes
Production agentic platform with custom skills	❌ No — too opaque
Multi-model with cost control	❌ No — use LiteLLM
Complex stateful workflows	❌ No — use LangGraph directly
Bottom line: LangChain is best for RAG pipelines and quick prototypes. For a production platform like ours that needs full control over agents, skills, observability, and multi-model routing — it adds complexity without benefit. LangGraph (which we do use) is actually LangChain's own acknowledgment that their original agent design was insufficient.