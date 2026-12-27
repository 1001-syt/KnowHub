"""入港演示"""


class Gate:
    @staticmethod
    async def login(name: str):
        """核对姓名"""
        return bool(name)
