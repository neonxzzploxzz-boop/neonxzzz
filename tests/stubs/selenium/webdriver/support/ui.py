"""Stub de selenium.webdriver.support.ui."""


class WebDriverWait(object):
    """Espera que evalua la condicion UNA vez (el driver es un fake)."""

    def __init__(self, driver, timeout, poll_frequency=0.5, ignored_exceptions=None):
        self.driver = driver
        self.timeout = timeout
        self.poll_frequency = poll_frequency

    def until(self, method, message=""):
        return method(self.driver)

    def until_not(self, method, message=""):
        return method(self.driver)
