from datetime import datetime, timezone


def build_status_stats(records, property_name, property_type):
    """Build status counts, percentages and colors."""

    counts = {}
    colors = {}

    for record in records:
        props = record.get("properties", {})
        prop = props.get(property_name, {})

        value = prop.get(property_type)

        if not value:
            status_name = "Unknown"
            color = "gray"
        else:
            status_name = value.get("name", "Unknown")
            color = value.get("color", "gray")

        counts[status_name] = counts.get(status_name, 0) + 1
        colors[status_name] = color

    total = len(records)

    statuses = []

    for name, count in counts.items():
        statuses.append({
            "name": name,
            "count": count,
            "percent": round(count / total * 100, 1) if total else 0,
            "color": colors.get(name, "gray"),
        })

    return {
        "total": total,
        "status": counts,
        "statuses": statuses,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
