# src/ai_travel_agent/graph/prompts.py
import yaml
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def _load_agents_config() -> dict:
    """Load and cache the agents.yaml config (role/goal/backstory/llm per agent)."""
    path = Path(__file__).parent.parent / "config" / "agents.yaml"
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def get_agent_prompt(agent_name: str) -> str:
    """Return combined system prompt for agent from agents.yaml (role + goal + backstory)."""
    config = _load_agents_config()
    if agent_name not in config:
        raise KeyError(f"Agent '{agent_name}' not found in agents.yaml. "
                       f"Available: {list(config.keys())}")
    cfg = config[agent_name]
    role = cfg.get("role", "").strip()
    goal = cfg.get("goal", "").strip()
    backstory = cfg.get("backstory", "").strip()
    return f"Role: {role}\n\nGoal: {goal}\n\n{backstory}"


def get_agent_model(agent_name: str, default: str = "gpt-4o-mini") -> str:
    """Return the OpenAI model configured for agent_name's `llm:` field in agents.yaml."""
    config = _load_agents_config()
    return config.get(agent_name, {}).get("llm", default)
