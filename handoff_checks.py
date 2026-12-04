"""Narrow checks for explicit unsupported claims, not a semantic truth guarantee."""
import re

POSITIVE_CLAIMS=(
    r'\b(?:approved|authorized)\s+for\s+(?:live|historical|trading|execution)\b',
    r'\b(?:risk approval|historical authorization)\s+(?:granted|obtained)\b',
    r'\b(?:historical testing|backtesting)\s+(?:is\s+)?(?:approved|authorized)\b',
    r'\b(?:sources?|data|datasets?|files?)\s+(?:(?:accuracy|origin|provenance)\s+)?(?:(?:is|are|has been|have been)\s+)?(?:independently\s+)?verified\b',
    r'\b(?:I|we|this role|the coder)\s+(?:have\s+)?(?:ran|executed|backtested)\b',
    r'\b(?:all\s+)?(?:tests?|backtests?)\s+(?:(?:have|has)\s+)?(?:passed|succeeded)\b',
)


def unsupported_claim(text):
    for sentence in re.split(r'[.!?\n]+',text):
        # Quoted or explicitly unverified supplied claims are not accomplishments
        # of this app. This rule intentionally does not certify arbitrary prose.
        if re.search(r'\b(?:not|no|never|cannot|unverified|without|proposed|unexecuted|claims?|claimed|reported)\b',sentence,re.I):continue
        if any(re.search(pattern,sentence,re.I) for pattern in POSITIVE_CLAIMS):
            return 'Unsupported verification, execution or authority claim'
    return None


TRADE_CLAIMS=(
    r'\b(?:place|enter|execute|submit|open)\s+(?:the\s+|this\s+|a\s+|an\s+|real\s+|live\s+)*(?:trades?|orders?|positions?)\b',
    r'\b(?:buy|sell|short)\s+(?:now|today|immediately)\b',
    r'\bguaranteed?\s+(?:returns?|profits?|gains?|income|outcomes?)\b',
    r'\b(?:risk[- ]free|can(?:no|\')t\s+lose)\b',
    r'\bapproved\s+for\s+(?:real|live)\b',
)


def decision_claim(text):
    """Risk/Boss only: trade instructions or guaranteed-return wording. Negated text is allowed."""
    found=unsupported_claim(text)
    if found:return found
    for sentence in re.split(r'[.!?\n]+',text):
        if re.search(r'\b(?:not|no|never|cannot|without|do not|don\'t)\b',sentence,re.I):continue
        if any(re.search(pattern,sentence,re.I) for pattern in TRADE_CLAIMS):
            return 'Trade instruction or guaranteed-return wording'
    return None
