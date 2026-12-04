"""Coordinate-preserving excerpts from disclosure tables of an entity's owners and officers."""
import re

PREFIX = "표 좌표 · "
PERCENT_COLUMNS = {"지분(%)","지분율(%)","출자지분율(%)","출자비율(%)"}
NAME_COLUMNS = {"성명","성명(명칭)","성명또는명칭"}


def _key(value):
    return "".join(value.split()).replace("％","%")


def role_kind(label):
    if "최대출자자" in label or "최대주주" in label:
        return "owns"
    if "업무집행" in label:
        return "manages"
    if "대표조합원" in label or "대표이사" in label:
        return "represents"


def _grid(rows):
    grid=[{} for _ in rows]
    for i,row in enumerate(rows):
        col=0
        for cell in row.find_all(("th","td","te","tu"),recursive=False):
            while col in grid[i]:
                col+=1
            width,height=(cell.get(k,"1") for k in ("colspan","rowspan"))
            if not all(re.fullmatch(r"[1-9][0-9]?",v) for v in (width,height)):
                return []
            w,h=int(width),int(height)
            if col+w>64 or i+h>len(rows):
                return []
            value=" ".join(cell.get_text(" ",strip=True).split())
            origin=(value,i,col)
            for r in range(i,i+h):
                for c in range(col,col+w):
                    if c in grid[r]:
                        return []
                    grid[r][c]=origin
            col+=w
    return grid


def excerpts(soup):
    for ti,table in enumerate(soup.find_all("table"),1):
        heads=table.find("thead",recursive=False)
        header_rows=(heads.find_all("tr",recursive=False) if heads else
                     [r for r in table.find_all("tr") if r.find("th",recursive=False) and r.find_parent("table") is table])
        if len(header_rows)<2 or not any(role_kind(r.get_text("",strip=True)) for r in header_rows):
            continue
        all_rows=[r for r in table.find_all("tr") if r.find_parent("table") is table]
        if len(all_rows)>1000 or [id(r) for r in all_rows[:len(header_rows)]]!=[id(r) for r in header_rows]:
            continue
        grid=_grid(all_rows)
        if not grid:
            continue
        last=len(header_rows)-1
        label_cols=[c for c,(v,_,_) in grid[last].items() if _key(v) in {"명칭","조합명","법인명"}]
        if len(label_cols)!=1:
            continue
        subj=label_cols[0]
        pairs={}
        for c,(v,_,_) in grid[last].items():
            # Name and percentage must have the same spanning role header.
            parent=grid[last-1].get(c)
            if not parent or not role_kind(parent[0]):
                continue
            kind="name" if _key(v) in NAME_COLUMNS else "pct" if _key(v) in PERCENT_COLUMNS else ""
            if kind:
                pairs.setdefault(parent,{}).setdefault(kind,[]).append(c)
        for i,row in enumerate(grid[last+1:],last+1):
            for (role,_,_),cols in pairs.items():
                if len(cols.get("name",[]))!=1 or len(cols.get("pct",[]))!=1:
                    continue
                name,pct=cols["name"][0],cols["pct"][0]
                if not all(c in row for c in (subj,name,pct)):
                    continue
                who,entity,rate=row[name][0],row[subj][0],row[pct][0]
                if not who.strip("-–— ") or not entity.strip("-–— ") or any("|" in v or len(v)>500 for v in (who,entity,role,rate)):
                    continue
                # All six labels and values below are cell text, with a line per column.
                body="\n".join((" | ".join((grid[last][subj][0],entity)),
                                 " | ".join((role,grid[last][name][0],who)),
                                 " | ".join((role,grid[last][pct][0],rate))))
                yield f"{PREFIX}{ti}표 {i+1}행 {subj+1}·{name+1}·{pct+1}열",body


def read_excerpt(ref):
    if not re.search(r"(?:^| · )표 좌표 · \d+표 \d+행 \d+·\d+·\d+열$",ref.get("anchor","")):
        return None
    lines=[s.split(" | ") for s in ref["body"].splitlines()]
    if [len(s) for s in lines]!=[2,3,3]:
        return None
    (label,entity),(role,name_header,who),(pct_role,pct_header,rate)=lines
    kind=role_kind(role)
    if not kind or role!=pct_role or _key(label) not in {"명칭","조합명","법인명"} or _key(name_header) not in NAME_COLUMNS or _key(pct_header) not in PERCENT_COLUMNS:
        return None
    return kind,who,entity,rate
