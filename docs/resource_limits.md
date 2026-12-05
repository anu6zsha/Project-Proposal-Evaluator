# Departmental Resource Limits for Student Projects

## 1. Purpose
These limits are binding. A proposal that exceeds a hard limit cannot be accepted as submitted, whatever its academic merit. Reviewers must name the limit that is exceeded.

## 2. Budget Cap
The total project budget must not exceed INR 50,000. The itemised budget must add up to the declared total (a difference above 2 percent is treated as an error).

## 3. Budget Composition
Allowed categories are hardware, cloud, software, travel, materials, and contingency. Hardware may not exceed 40 percent of the total, cloud services 30 percent, and software licences 20 percent. A contingency line is encouraged but may not exceed 10 percent of the total.

## 4. Compute Allocation
Each project may use at most 120 GPU hours on the department cluster. Requests above this need a written exception from the Head of Department and cannot be approved at mentor level.

## 5. Duration and Team Size
Projects run for at least 4 and at most 16 weeks. Teams have between 1 and 4 students.

## 6. Ethics and Human Subjects
Any project that collects data from human participants must describe an ethics plan: consent, anonymisation and data retention. Without an ethics plan the proposal cannot be accepted.

## 7. Prohibited Work
The department does not sponsor malware, ransomware, spyware, keyloggers, or covert surveillance of individuals. Such proposals are rejected outright.

## 8. Required Submission Fields
Every submission must contain: title, student name and email, mentor name and email, abstract, objectives, methodology, tech stack, duration in weeks, team size, GPU hours, human-subjects flag, total budget and an itemised budget.

```limits
{
  "max_budget_inr": 50000,
  "budget_tolerance_pct": 2,
  "max_duration_weeks": 16,
  "min_duration_weeks": 4,
  "min_team": 1,
  "max_team": 4,
  "max_gpu_hours": 120,
  "max_contingency_pct": 10,
  "category_caps_pct": {"hardware": 40, "cloud": 30, "software": 20},
  "allowed_categories": ["hardware", "cloud", "software", "travel", "materials", "contingency"],
  "prohibited_keywords": ["malware", "ransomware", "spyware", "keylogger", "covert surveillance"],
  "required_fields": ["title", "student_name", "student_email", "mentor_name", "mentor_email", "abstract", "objectives", "methodology", "tech_stack", "duration_weeks", "team_size", "gpu_hours", "budget_total", "budget_items"]
}
```
