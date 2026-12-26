def rupees(paise):
    """Whole rupees with Indian digit grouping."""
    n = int(round(paise / 100))
    sign, text = "-" if n < 0 else "", str(abs(n))
    head, tail = text[:-3], text[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return f"{sign}₹{','.join(groups + [tail])}"
