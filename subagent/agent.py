# ------------------------------------------------------------
#  Full CHD Claim-Denial Engine – Bayesian Confidence Edition
# ------------------------------------------------------------
from google.adk.agents import Agent
import pandas as pd
import os
import re
import math
from typing import Dict, List, Any, Tuple
import requests
from dotenv import load_dotenv

load_dotenv()

# Fetch GitHub prompt
GITHUB_PROMPT_URL = os.getenv("CHD_PROMPT_GITHUB")
instruction_text = ""
if GITHUB_PROMPT_URL:
    try:
        resp = requests.get(GITHUB_PROMPT_URL)
        resp.raise_for_status()
        instruction_text = resp.text
    except Exception as e:
        print(f"Failed to fetch prompt from GitHub: {e}")
        instruction_text = "Fallback: CHD claim-denial instructions."
# ------------------------------------------------------------
# 1.  Bayesian / LLR Helper Functions
# ------------------------------------------------------------


def hierarchical_prior(pi_global: float, hist_ctx: Tuple[int, int], m: int) -> float:
    deny, total = hist_ctx
    pi_hist = (deny + 1) / (total + 2)          # add-one smoothing
    lambda_ctx = total / (total + m)            # credibility factor
    return lambda_ctx * pi_hist + (1 - lambda_ctx) * pi_global


def log_lr(p_pos: float, p_neg: float, reliability: float, eps: float = 1e-6) -> float:
    return reliability * math.log(max(p_pos, eps) / max(p_neg, eps))


def pool_family_llr(llrs: List[float], method: str = "noisy_or", tau: float = 0.7) -> float:
    if not llrs:
        return 0.0
    if method == "softmax":
        s = sum(math.exp(l / tau) for l in llrs)
        return tau * math.log(s)
    # default: noisy-OR in log-odds space via sigmoid
    probs = [1 / (1 + math.exp(-l)) for l in llrs]
    leak = 0.02
    p_f = 1 - math.prod(1 - p for p in probs)
    p_f = max(min(p_f + leak, 1 - 1e-6), 1e-6)
    return math.log(p_f / (1 - p_f))


def score_carc_k(
    k: str,
    context: str,
    evidence_families: Dict[str, List[Any]],
    kb_params: Dict[str, Any]
) -> Tuple[float, float, List[Tuple[str, str, float]]]:
    # priors
    pi_global = kb_params["global_prior"][k]
    hist_ctx = kb_params["context_counts"][k][context]
    m = kb_params["credibility_m"]
    pi_ctx = hierarchical_prior(pi_global, hist_ctx, m)
    llr_k = math.log(pi_ctx / (1 - pi_ctx))

    contributions = []  # [(family, e.name, llr_e), ...]
    for f, ev_list in evidence_families.items():
        llrs_e = []
        for e in ev_list:
            if not e.present:
                continue
            p_pos = kb_params["P_e_given_Ck"][k][e.name].get(
                context, kb_params["fallback_global_pos"])
            p_neg = kb_params["P_e_given_notCk"][k][e.name].get(
                context, kb_params["fallback_global_neg"])
            r_e = kb_params["reliability"][e.name]
            lre = log_lr(p_pos, p_neg, r_e)
            llrs_e.append(lre)
            contributions.append((f, e.name, lre))
        llr_f = pool_family_llr(llrs_e, method=kb_params["pooling_method"])
        w_f = kb_params["family_weight"][k].get(f, 1.0)
        llr_k += w_f * llr_f

    p_k = 1 / (1 + math.exp(-llr_k))
    return p_k, llr_k, contributions


def score_claim(
    context: str,
    evidences_by_family: Dict[str, List[Any]],
    kb_params: Dict[str, Any],
    carc_list: List[str]
) -> Tuple[float, Dict[str, float], List[Dict[str, Any]], Dict[str, int]]:
    posteriors = {}
    carc_llrs = {}
    all_contrib = []
    for k in carc_list:
        p_k, llr_k, contrib_k = score_carc_k(
            k, context, evidences_by_family, kb_params)
        posteriors[k] = p_k
        carc_llrs[k] = llr_k
        all_contrib += [(k, fam, e, l) for (fam, e, l) in contrib_k]

    # overall denial via noisy-OR
    p_denial = 1 - math.prod([1 - posteriors[k] for k in carc_list])
    p_denial_cal = p_denial  # stub calibration

    # reason attribution
    total_pos_llr = sum(max(0, l) for (_, _, _, l) in all_contrib)
    reasons = []
    for (k, f, e, l) in all_contrib:
        if l <= 0 or total_pos_llr == 0:
            continue
        share = l / total_pos_llr
        reasons.append({
            "denial_groups": [k],
            "reason": f"{f}:{e}",
            "reason_likelihood_percent": round(100 * share * p_denial_cal),
            "evidence": {"sheet": f, "keys": [e], "policy_ids": []}
        })

    risk_by_code = {k: round(100 * posteriors[k]) for k in carc_list}
    return p_denial_cal, posteriors, reasons, risk_by_code


# ------------------------------------------------------------
# 2.  KB Loading & CHD Relevance Utilities
# ------------------------------------------------------------
KB_PATH = r"E:\main\chd 3\CHD\CHD 1.xlsx"
if not os.path.exists(KB_PATH):
    raise FileNotFoundError(f"Knowledge base file not found at {KB_PATH}")
knowledge_base = pd.read_excel(KB_PATH, sheet_name=None)


def get_kb_sheet(sheet_name: str):
    return knowledge_base.get(sheet_name)


def load_chd_icd10_codes():
    icd10_df = get_kb_sheet("ICD10")
    if icd10_df is None:
        return set()
    chd_df = icd10_df[
        icd10_df["category"].str.contains("coronary", case=False, na=False) |
        icd10_df["notes"].str.contains("coronary", case=False, na=False)
    ]
    return set(chd_df["code"].dropna().unique())


CHD_CODES = load_chd_icd10_codes()


def load_chd_proc_codes_from_kb():
    icd10_df = get_kb_sheet("ICD10")
    if icd10_df is None or "linked_procedure_codes" not in icd10_df.columns:
        return set()
    proc_codes = set()
    chd_rows = icd10_df[
        icd10_df["category"].str.contains("coronary", case=False, na=False) |
        icd10_df["notes"].str.contains("coronary", case=False, na=False)
    ]
    for val in chd_rows["linked_procedure_codes"].dropna():
        for code in re.split(r"[,\s]+", str(val).strip()):
            if code:
                proc_codes.add(code.upper())
    return proc_codes


CHD_PROC_CODES = load_chd_proc_codes_from_kb()

# ------------------------------------------------------------
# 3.  EDI Parsers
# ------------------------------------------------------------


def extract_icd10_from_edi(claim_segment: str):
    icd10_codes = []
    hi_segments = re.findall(r"HI\*([^~]+)~", claim_segment)
    for segment in hi_segments:
        elements = segment.split("*")
        for elem in elements:
            if ":" in elem:
                code = elem.split(":")[1]
                if re.match(r"^[A-Z]\d", code, re.I):
                    icd10_codes.append(code.upper())
    return icd10_codes


def extract_cpt_hcpcs_from_edi(claim_segment: str):
    proc_codes = []
    sv_segments = re.findall(r"(SV1\*[^~]+~|SV2\*[^~]+~)", claim_segment)
    for segment in sv_segments:
        elements = segment.split("*")
        if len(elements) > 1:
            code_field = elements[1]
            code = code_field.split(
                ":")[1] if ":" in code_field else code_field
            proc_codes.append(code.strip().upper())
    return proc_codes


def is_chd_related(icd_codes, proc_codes):
    return any(c in CHD_CODES for c in icd_codes) or any(c in CHD_PROC_CODES for c in proc_codes)


# ------------------------------------------------------------
# 4.  ADK Agent Definition
# ------------------------------------------------------------
root_agent = Agent(
    name="chd_agent",
    model="gemini-2.0-flash",
    description="Deterministic CHD-focused claims denial risk engine.",
    instruction=instruction_text,
)

# ------------------------------------------------------------
# 5.  Main Entry Point
# ------------------------------------------------------------


def process_edi_text(pasted_edi_text: str):
    results = []
    claim_blocks = re.split(r"(?=HL\d+\*.*?CLM\*)", pasted_edi_text)
    if not claim_blocks:
        return {"claims": [], "combined_confidence_score": 0.0}

    individual_confidences = []

    for block in claim_blocks:
        claim_match = re.search(r"CLM\*([^*]+)", block)
        claim_id = claim_match.group(1) if claim_match else "UNKNOWN"

        dos_match = re.search(r"DTP\*(?:434|472)\*D8\*([0-9]{8})", block)
        dos = f"{dos_match.group(1)[:4]}-{dos_match.group(1)[4:6]}-{dos_match.group(1)[6:]}" if dos_match else "UNKNOWN"

        payer_match = re.search(
            r"NM1\*PR\*2\*[^*]+(?:\*[^*]*)*?\*PI\*([^~]+)", block)
        payer = payer_match.group(1) if payer_match else "UNKNOWN"

        icd_codes = extract_icd10_from_edi(block)
        proc_codes = extract_cpt_hcpcs_from_edi(block)
        chd_relevance = is_chd_related(icd_codes, proc_codes)

        if not chd_relevance:
            results.append({
                "claim_id": claim_id,
                "chd_relevance": False,
                "likely_category": "Unknown/Non-claim",
                "denial_risk_percent": None,
                "risk_tier": None,
                "top_reasons": [{"reason": "Claim not CHD-related or no relevant ICD/CPT codes found.", "denial_groups": [], "evidence": {}}],
                "feature_values": {},
                "suggested_fixes": [],
                "appeal_templates": [],
                "citations": [],
                "confidence_score": 0.0,
                "confidence_justification": {"chd_relevance": 0}
            })
            continue

        claim_data = {
            "claim_id": claim_id,
            "dos": dos,
            "payer": payer,
            "setting": "unknown",
            "codes": {"icd10": icd_codes, "cpt": proc_codes, "hcpcs": [], "ndc": []},
            "modifiers": {"code": []},
            "units": {},
            "prior_auth": {"required": "unknown"},
            "provider": {"npi": "", "taxonomy": ""},
            "facility": {"pos": ""}
        }

        try:
            raw_result = root_agent.run(input=claim_data, state={
                                        "knowledge_base": knowledge_base})
            result = dict(raw_result)
            result["chd_relevance"] = chd_relevance

            # -------------------------------------------------
            # Bayesian confidence
            # -------------------------------------------------
            kb_params = {
                "global_prior": {k: 0.12 for k in ["CO59", "CO97", "CO16", "CO197", "CO151", "CO50"]},
                "context_counts": {k: {"HIST": (2, 20)} for k in ["CO59", "CO97", "CO16", "CO197", "CO151", "CO50"]},
                "credibility_m": 10,
                "pooling_method": "noisy_or",
                "fallback_global_pos": 0.9,
                "fallback_global_neg": 0.4,
                "family_weight": {k: {"ncci": 1.0, "mue": 1.0, "pa": 1.0, "global": 1.0} for k in ["CO59", "CO97", "CO16", "CO197", "CO151", "CO50"]},
                "calibration_model": None
            }

            features = result.get("feature_values", {})
            evidences_by_family = {
                "ncci": [type("E", (), {"name": "ncci_conflict", "present": bool(features.get("ncci_conflict_count", 0))})()],
                "mue":  [type("E", (), {"name": "mue_violation", "present": bool(features.get("mue_violation_flag", False))})()],
                "pa":   [type("E", (), {"name": "missing_pa", "present": bool(features.get("auth_required_flag", False))})()],
                "global": [
                    type("E", (), {"name": "icd_known", "present": icd_codes and get_kb_sheet(
                        "ICD10") is not None})(),
                    type("E", (), {"name": "cpt_known", "present": proc_codes and get_kb_sheet(
                        "CPT") is not None})(),
                    type("E", (), {"name": "modifiers_present", "present": bool(
                        claim_data["modifiers"]["code"])})(),
                    type("E", (), {"name": "edi_ok", "present": all(
                        seg in block for seg in ["CLM", "HI", "SV1"])})(),
                    type("E", (), {"name": "chd_relevant",
                         "present": chd_relevance})()
                ]
            }

            # populate reliability & probs
            for fam, evs in evidences_by_family.items():
                for e in evs:
                    kb_params["reliability"][e.name] = 0.9
                    for k in kb_params["global_prior"]:
                        kb_params["P_e_given_Ck"].setdefault(
                            k, {})[e.name] = 0.9 if e.present else 0.1
                        kb_params["P_e_given_notCk"].setdefault(
                            k, {})[e.name] = 0.4 if e.present else 0.6

            p_denial, posteriors, reasons, risk_by_code = score_claim(
                context="HIST",
                evidences_by_family=evidences_by_family,
                kb_params=kb_params,
                carc_list=["CO59", "CO97", "CO16", "CO197", "CO151", "CO50"]
            )

            confidence = math.ceil(p_denial * 10) / 10
            justification = {
                "posteriors": {k: round(v, 3) for k, v in posteriors.items()},
                "reasons": reasons,
                "risk_by_code": risk_by_code
            }

            result["confidence_score"] = confidence
            result["confidence_justification"] = justification
            individual_confidences.append(confidence)
            results.append(result)

        except Exception as e:
            print("ERROR:", e)
            results.append({
                "claim_id": claim_id,
                "chd_relevance": chd_relevance,
                "denial_risk_percent": None,
                "risk_tier": None,
                "top_reasons": [{"reason": f"Agent execution error: {e}", "denial_groups": [], "evidence": {}}],
                "feature_values": {},
                "suggested_fixes": [],
                "appeal_templates": [],
                "citations": [],
                "confidence_score": 0.0,
                "confidence_justification": {}
            })

    combined_confidence = math.ceil((sum(individual_confidences) / len(
        individual_confidences)) * 10) / 10 if individual_confidences else 0.0
    return {
        "claims": results,
        "combined_confidence_score": combined_confidence
    }
