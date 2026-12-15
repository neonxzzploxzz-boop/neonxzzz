"""Stub de selenium.webdriver.support.expected_conditions."""


def presence_of_element_located(locator):
    """Devuelve la condicion que el WebDriverWait evalua."""

    def _condition(driver):
        return driver.find_element(*locator)

    return _condition


def presence_of_all_elements_located(locator):
    def _condition(driver):
        return driver.find_elements(*locator)

    return _condition


def element_to_be_clickable(locator):
    def _condition(driver):
        return driver.find_element(*locator)

    return _condition


def visibility_of_element_located(locator):
    def _condition(driver):
        return driver.find_element(*locator)

    return _condition
