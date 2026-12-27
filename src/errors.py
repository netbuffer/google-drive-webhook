"""公开运行时的统一异常类型。"""


class BridgeError(Exception):
    """桥接运行时所有异常的基类。"""


class ConfigurationError(BridgeError):
    """配置缺失或非法（退出码 2）。"""


class BundleError(ConfigurationError):
    """加密 job bundle 校验失败或解码失败。"""


class AccessDeniedError(ConfigurationError):
    """触发者不在加密 job bundle 的允许名单中。"""


class DriveError(BridgeError):
    """Google Drive API 调用失败。"""
