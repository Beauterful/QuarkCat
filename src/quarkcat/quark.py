# -*- coding: utf-8 -*-
"""夸克网盘分享解析：匿名 stoken → 递归文件列表 → 直链（不依赖浏览器与插件）"""
import json
import re
import urllib.error
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
BASE = "https://drive-pc.quark.cn/1/clouddrive/"
PREVIEW = "https://drive.quark.cn/1/clouddrive/share/sharepage/rich_text/preview"
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class ShareError(Exception):
    def __init__(self, msg, need_passcode=False):
        super().__init__(msg)
        self.need_passcode = need_passcode


def _load(req, timeout=25):
    try:
        with OPENER.open(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode("utf-8", "replace"))
        except Exception:
            return {"code": -1, "message": "HTTP %s" % e.code}
    except Exception as e:
        return {"code": -1, "message": str(e)}


def _get(url, headers=None, timeout=25):
    h = {"User-Agent": UA}
    if headers:
        h.update(headers)
    return _load(urllib.request.Request(url, headers=h), timeout)


def _post(url, body, timeout=25):
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={
        "Content-Type": "application/json", "User-Agent": UA})
    return _load(req, timeout)


def extract_share(text, passcode=""):
    """从分享文案中提取 (pwd_id, 分享链接, 提取码)"""
    text = str(text or "").strip()
    m = re.search(r"(?:https?://[A-Za-z0-9.\-]*quark\.cn)?/s/([A-Za-z0-9]+)", text)
    if not m:
        return None, "", ""
    pwd_id = m.group(1)
    url = "https://pan.quark.cn/s/" + pwd_id
    for mm in re.finditer(r"https?://[^\s，。；、\"'<>]+", text):
        if "/s/" + pwd_id in mm.group(0):
            url = mm.group(0)
            break
    code = str(passcode or "").strip()
    if not code:
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        code = (q.get("pwd") or [""])[0]
    if not code:
        mm = re.search(r"(?:提取码|访问码|密码)\s*[:：]?\s*([A-Za-z0-9]{4})", text)
        if mm:
            code = mm.group(1)
    return pwd_id, url, code


def _stoken(pwd_id, passcode=""):
    r = _post(BASE + "share/sharepage/token?pr=ucpro&fr=pc",
              {"pwd_id": pwd_id, "passcode": passcode})
    if r.get("code") == 0 and (r.get("data") or {}).get("stoken"):
        return r["data"]["stoken"]
    msg = str(r.get("message") or r.get("msg") or "分享链接解析失败")
    if re.search(r"提取码|密码|passcode|pwd", msg, re.I):
        raise ShareError("该分享需要提取码" + ("，请检查后重试" if passcode else "，请填写提取码"), True)
    raise ShareError("链接解析失败：%s" % msg)


def _collect(pwd_id, stoken, pdir_fid="0", parent_token="", depth=0, out=None):
    out = [] if out is None else out
    q = urllib.parse.urlencode({
        "pr": "ucpro", "fr": "pc", "pwd_id": pwd_id, "stoken": stoken,
        "pdir_fid": pdir_fid, "share_fid_token": parent_token, "force": 0,
        "_page": 1, "_size": 100, "_fetch_banner": 0, "_fetch_share": 0,
        "_fetch_total": 0, "_sort": "file_type:asc,file_name:asc",
    })
    r = _get(BASE + "share/sharepage/detail?" + q)
    if r.get("code") != 0:
        raise ShareError("读取文件列表失败：%s" % (r.get("message") or "未知错误"))
    for f in (r.get("data") or {}).get("list") or []:
        if f.get("dir"):
            if depth < 6:
                try:
                    _collect(pwd_id, stoken, f.get("fid", ""), f.get("share_fid_token", ""),
                             depth + 1, out)
                except Exception:
                    pass
        else:
            out.append(f)
    return out


def list_files(pwd_id, passcode=""):
    """返回 (stoken, 文件列表[按体积降序])"""
    st = _stoken(pwd_id, passcode)
    files = []
    for f in _collect(pwd_id, st):
        if isinstance(f, dict) and f.get("fid"):
            files.append({
                "fid": f["fid"],
                "name": f.get("file_name") or "未命名文件",
                "size": int(f.get("size") or 0),
                "token": f.get("share_fid_token") or "",
            })
    files.sort(key=lambda x: x["size"], reverse=True)
    return st, files


def download_url(pwd_id, stoken, fid, fid_token="", timeout=30):
    """取直链；fid_token 为空时自动翻一次文件列表查找"""
    if not fid_token:
        for f in _collect(pwd_id, stoken):
            if f.get("fid") == fid:
                fid_token = f.get("share_fid_token") or ""
                break
    q = urllib.parse.urlencode({
        "pr": "ucpro", "fr": "h5", "fid": fid, "fid_token": fid_token,
        "pwd_id": pwd_id, "stoken": stoken,
    })
    r = _get(PREVIEW + "?" + q, {
        "Referer": "https://vt.quark.cn/", "Origin": "https://vt.quark.cn",
        "x-clouddrive-st": "null"}, timeout=timeout)
    url = ((r.get("data") or {}).get("download_url") or "")
    if r.get("code") == 0 and url:
        return url
    raise ShareError("获取直链失败：%s" % (r.get("message") or r.get("msg") or "直链为空"))
