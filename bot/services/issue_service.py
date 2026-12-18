from services.api_client import api


class IssueService:
    @staticmethod
    def headers(access_token):
        return {"Authorization": f"Bearer {access_token}"}

    async def create_washer_issue(self, washer_id, text, access_token):
        return await api.post(
            "/issues",
            json={
                "target_type": "WASHER",
                "target_id": washer_id,
                "text": text,
            },
            headers=self.headers(access_token),
        )

    async def get_my_issues(self, access_token, page=1, page_size=10):
        return await api.get(
            "/issues/me",
            params={"page": page, "page_size": page_size},
            headers=self.headers(access_token),
        )


issue_service = IssueService()
