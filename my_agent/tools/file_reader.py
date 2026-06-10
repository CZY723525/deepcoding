def search_in_file(filepath: str, keyword: str) -> str:
    """在文件中搜索关键词，返回包含关键词的段落"""
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            content = f.read()
    except FileNotFoundError:
        return f"文件不存在: {filepath}"

    blocks = content.strip().split("\n\n")

    matched = []
    for block in blocks:
        if keyword.lower() in block.lower():
            matched.append(block.strip())

    if matched:
        return "\n---\n".join(matched)
    else:
        return f"没有找到关于 '{keyword}' 的信息"
