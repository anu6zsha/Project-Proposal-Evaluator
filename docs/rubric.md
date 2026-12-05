# Departmental Project Proposal Rubric

## 1. Scoring Method
Every proposal is scored on five criteria, each from 0 (absent) to 5 (excellent). The weighted average gives the rubric score out of 5. Scores must be justified using only this rubric, the resource limits and the department guidelines.

## 2. Criteria

### 2.1 Problem clarity (weight 20%)
The problem, the affected users and the success condition are stated in concrete terms. A score of 4 or 5 requires a measurable target (for example "reduce X by 30%"). Vague goals such as "improve efficiency" score 2 or lower.

### 2.2 Novelty and value (weight 15%)
The proposal explains what already exists and what is new or better. Re-implementing a tutorial without an extension scores 2 or lower. Applying a known method to a local, under-served problem is acceptable novelty.

### 2.3 Technical feasibility (weight 25%)
The chosen technologies can realistically be delivered by the team inside the duration and compute limits. The student must show prior skill, or a learning plan, for each major technology.

### 2.4 Methodology and evaluation plan (weight 25%)
The proposal lists data sources, a baseline, metrics and a testing approach. A proposal without a baseline and at least one metric cannot score above 2 on this criterion.

### 2.5 Deliverables and impact (weight 15%)
Deliverables are named: working code in version control, a written report and a demo. Real users or a named stakeholder strengthen the score.

## 3. Verdict Thresholds
A weighted score of 3.8 or more supports ACCEPT. A score from 2.6 up to 3.8 supports REVISE (resubmit after changes). A score below 2.6 supports REJECT. These thresholds never override a hard resource limit.

```rubric
{
  "criteria": {
    "problem_clarity": {"label": "Problem clarity", "weight": 0.20},
    "novelty_value": {"label": "Novelty and value", "weight": 0.15},
    "technical_feasibility": {"label": "Technical feasibility", "weight": 0.25},
    "methodology": {"label": "Methodology and evaluation plan", "weight": 0.25},
    "deliverables_impact": {"label": "Deliverables and impact", "weight": 0.15}
  },
  "thresholds": {"accept": 3.8, "revise": 2.6}
}
```
