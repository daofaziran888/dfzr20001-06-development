"""装车请求服务命名模块。"""
from app.services.temperature_resources import LoadingRequestService, loading_request_service


class LoadingService(LoadingRequestService):
    MODULE = "loading"


loading_service = loading_request_service

__all__ = ["LoadingService", "LoadingRequestService", "loading_service", "loading_request_service"]
