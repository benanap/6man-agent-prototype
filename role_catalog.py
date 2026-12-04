"""Shared role names and supported research routes; no execution authority."""

ROLE_TITLES = {
    'researcher': 'Researcher', 'news': 'News Analyst', 'strategist': 'Strategist',
    'coder': 'Coder', 'risk': 'Risk Manager', 'boss': 'Boss',
}
ROLE_ORDER = tuple(ROLE_TITLES)
WORKFLOW_ROLES = {
    'researcher': ('researcher',),
    'researcher_news': ('researcher', 'news'),
    'full_research': ROLE_ORDER,
}
ROLE_SCOPES = {
    'researcher': 'Submitted evidence and bounded structural CSV checks',
    'news': 'Supplied eligible headlines and the Researcher handoff',
    'strategist': 'Research questions and evidence needed for a proposal',
    'coder': 'Validation checklist only; no generated code is executed',
    'risk': 'Veto role: REJECT, REVISE or APPROVE FOR SIMULATION ONLY; code can only tighten the model',
    'boss': 'Final status set by code, nine-part report and trade-log row; never a trade instruction',
}
