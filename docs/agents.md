# Agent frameworks

Give your agent a search tool: wrap `client.search()` in a function that returns text.
Every framework below uses this one. For ready-made answers instead of passages, call
`client.ask()` in it.

The snippets assume a `client` opened with `with LightOn() as client:`. Open it once, and
keep it open for as long as your agent runs.

```python
def lighton_search(query: str) -> str:
    """Search the company's documents for passages relevant to the query."""
    resp = client.search(query, workspaces=[42], max_results=5)
    return "\n\n".join(f"[{r.source.filename}] {r.content}" for r in resp.results)
```

The function's name and docstring tell the agent when to use it.

## LangChain and LangGraph

```python
# pip install langchain langchain-openai
from langchain.agents import create_agent

agent = create_agent("openai:gpt-5", tools=[lighton_search])    # a LangGraph graph
agent.invoke({"messages": [{"role": "user", "content": "What were Q4 revenues?"}]})
```

To bind the tool to a model yourself:

```python
# pip install langchain-core
from langchain_core.tools import tool

lighton_tool = tool(lighton_search)            # then llm.bind_tools([lighton_tool])
```

## LlamaIndex

```python
# pip install llama-index-core
from llama_index.core.tools import FunctionTool

lighton_tool = FunctionTool.from_defaults(fn=lighton_search)
```

## OpenAI Agents SDK

```python
# pip install openai-agents
from agents import Agent, function_tool

agent = Agent(name="Search", tools=[function_tool(lighton_search)])
```

## CrewAI

```python
# pip install crewai
from crewai.tools import tool

lighton_tool = tool("lighton_search")(lighton_search)
```
