# Reusable KIDDO Library Module (loaded via 'from "lib/stats_helper.kid" use ...')

define grade_letter(score):
    if score >= 90:
        return "A"
    else if score >= 80:
        return "B"
    else if score >= 70:
        return "C"
    return "D"
