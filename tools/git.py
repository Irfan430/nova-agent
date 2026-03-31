"""
NOVA Git Tool
Git CLI + GitHub API — complete version control control
"""
import os
import asyncio
import json
from loguru import logger
from tools.base import BaseTool, ToolResult


class GitTool(BaseTool):
    name = "git_tool"

    def __init__(self):
        self._github_token = os.getenv("GITHUB_TOKEN", "")

    async def _run_git(self, args: str, cwd: str = ".") -> ToolResult:
        """Git command চালাও"""
        try:
            proc = await asyncio.create_subprocess_shell(
                f"git {args}",
                cwd=cwd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=30)
            out = stdout.decode("utf-8", errors="replace").strip()
            err = stderr.decode("utf-8", errors="replace").strip()
            if proc.returncode == 0:
                return ToolResult(success=True, output=out or err)
            else:
                return ToolResult(success=False, error=err or out)
        except asyncio.TimeoutError:
            return ToolResult(success=False, error="Git command timed out")
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def git_status(self, repo_path: str = ".") -> ToolResult:
        """Working directory status দেখো"""
        return await self._run_git("status", cwd=repo_path)

    async def git_add(self, repo_path: str = ".", files: str = ".") -> ToolResult:
        """Files stage করো"""
        return await self._run_git(f"add {files}", cwd=repo_path)

    async def git_commit(self, repo_path: str = ".", message: str = "Update") -> ToolResult:
        """Commit করো"""
        # Escape double quotes in message
        safe_msg = message.replace('"', '\\"')
        return await self._run_git(f'commit -m "{safe_msg}"', cwd=repo_path)

    async def git_push(self, repo_path: str = ".", remote: str = "origin", branch: str = "") -> ToolResult:
        """Remote-এ push করো"""
        branch_arg = f" {remote} {branch}" if branch else ""
        return await self._run_git(f"push{branch_arg}", cwd=repo_path)

    async def git_pull(self, repo_path: str = ".") -> ToolResult:
        """Remote থেকে pull করো"""
        return await self._run_git("pull", cwd=repo_path)

    async def git_clone(self, url: str, dest: str = "") -> ToolResult:
        """Repository clone করো"""
        dest_arg = f" {dest}" if dest else ""
        return await self._run_git(f"clone {url}{dest_arg}", cwd=".")

    async def git_log(self, repo_path: str = ".", n: int = 10) -> ToolResult:
        """Commit history দেখো"""
        return await self._run_git(
            f'log --oneline --graph --decorate -n {n}',
            cwd=repo_path
        )

    async def git_diff(self, repo_path: str = ".", file: str = None) -> ToolResult:
        """Changes দেখো"""
        file_arg = f" -- {file}" if file else ""
        return await self._run_git(f"diff{file_arg}", cwd=repo_path)

    async def git_branch(self, repo_path: str = ".") -> ToolResult:
        """সব branches দেখো"""
        return await self._run_git("branch -a", cwd=repo_path)

    async def git_checkout(self, repo_path: str = ".", branch: str = "") -> ToolResult:
        """Branch switch করো (বা তৈরি করো)"""
        # Try to checkout existing branch, if not found create it
        result = await self._run_git(f"checkout {branch}", cwd=repo_path)
        if not result.success and "did not match" in str(result.error):
            result = await self._run_git(f"checkout -b {branch}", cwd=repo_path)
        return result

    async def git_stash(self, repo_path: str = ".", action: str = "push") -> ToolResult:
        """Changes stash করো (push/pop/list)"""
        return await self._run_git(f"stash {action}", cwd=repo_path)

    async def git_init(self, repo_path: str = ".") -> ToolResult:
        """নতুন repo তৈরি করো"""
        return await self._run_git("init", cwd=repo_path)

    async def git_remote(self, repo_path: str = ".", action: str = "show") -> ToolResult:
        """Remote info দেখো"""
        return await self._run_git(f"remote {action}", cwd=repo_path)

    # === GitHub API ===

    async def _github_api(self, method: str, endpoint: str, data: dict = None) -> ToolResult:
        """GitHub REST API call"""
        if not self._github_token:
            return ToolResult(success=False, error="GITHUB_TOKEN not set in .env")
        try:
            import httpx
            headers = {
                "Authorization": f"token {self._github_token}",
                "Accept": "application/vnd.github.v3+json",
                "Content-Type": "application/json"
            }
            url = f"https://api.github.com{endpoint}"
            async with httpx.AsyncClient(timeout=30) as client:
                if method == "GET":
                    resp = await client.get(url, headers=headers)
                elif method == "POST":
                    resp = await client.post(url, headers=headers, json=data)
                elif method == "PATCH":
                    resp = await client.patch(url, headers=headers, json=data)
                else:
                    return ToolResult(success=False, error=f"Unknown method: {method}")
                resp.raise_for_status()
                return ToolResult(success=True, output=resp.json())
        except Exception as e:
            return ToolResult(success=False, error=str(e))

    async def github_list_repos(self, username: str = "") -> ToolResult:
        """GitHub repos দেখো"""
        endpoint = f"/users/{username}/repos" if username else "/user/repos"
        result = await self._github_api("GET", endpoint)
        if result.success:
            repos = [{"name": r["name"], "url": r["html_url"],
                      "description": r.get("description", ""),
                      "stars": r.get("stargazers_count", 0)}
                     for r in result.output[:20]]
            result.output = repos
        return result

    async def github_create_issue(self, repo: str, title: str, body: str = "") -> ToolResult:
        """GitHub issue তৈরি করো (format: owner/repo)"""
        return await self._github_api("POST", f"/repos/{repo}/issues",
                                       {"title": title, "body": body})

    async def github_list_prs(self, repo: str) -> ToolResult:
        """Open Pull Requests দেখো"""
        result = await self._github_api("GET", f"/repos/{repo}/pulls?state=open")
        if result.success:
            prs = [{"number": pr["number"], "title": pr["title"],
                    "url": pr["html_url"], "user": pr["user"]["login"]}
                   for pr in result.output[:10]]
            result.output = prs
        return result

    async def github_create_pr(self, repo: str, title: str, head: str,
                                base: str = "main", body: str = "") -> ToolResult:
        """Pull Request তৈরি করো"""
        return await self._github_api("POST", f"/repos/{repo}/pulls", {
            "title": title, "head": head, "base": base, "body": body
        })

    async def github_get_repo_info(self, repo: str) -> ToolResult:
        """Repository info পাও"""
        return await self._github_api("GET", f"/repos/{repo}")

    async def github_search_code(self, query: str, repo: str = "") -> ToolResult:
        """GitHub code search"""
        q = f"{query}+repo:{repo}" if repo else query
        return await self._github_api("GET", f"/search/code?q={q}&per_page=10")
