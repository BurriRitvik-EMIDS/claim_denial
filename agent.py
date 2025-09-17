# ------------------------------------------------------------
# Root Agent – CHD Claim Denial Risk Engine
# ------------------------------------------------------------
from subagent.agent import root_agent as chd_agent
from google.adk.agents import SequentialAgent

root_agent = SequentialAgent(
    name="Supervisor_CHD_Agent",
    description="A deterministic claims denial risk engine focused on Coronary Heart Disease (CHD) claims, "
    "combining rule-based validation with Bayesian scoring to assess denial likelihood across "
    "multiple CARC codes including CO59, CO97, CO16, CO197, CO151, and CO50. "
    "It uses a structured knowledge base and interprets EDI to compute risk scores, "
    "denial reasons, and confidence levels.",
    sub_agents=[
        chd_agent,
    ],
)
