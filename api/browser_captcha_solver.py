"""
Shopify Captcha Solver with Browser Automation
Bypasses advanced bot protection using real browser
"""

from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from webdriver_manager.chrome import ChromeDriverManager
import time
import re
import os
import requests

class BrowserCaptchaSolver:
    def __init__(self, headless=True):
        self.headless = headless
        self.driver = None
        self.session = requests.Session()
        
    def setup_driver(self):
        """Setup Chrome driver with stealth options"""
        chrome_options = Options()
        
        if self.headless:
            chrome_options.add_argument("--headless=new")
        
        # Stealth options
        chrome_options.add_argument("--disable-blink-features=AutomationControlled")
        chrome_options.add_argument("--no-sandbox")
        chrome_options.add_argument("--disable-dev-shm-usage")
        chrome_options.add_argument("--disable-web-security")
        chrome_options.add_argument("--allow-running-insecure-content")
        
        # User agent
        chrome_options.add_argument("--user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
        
        # Window size
        chrome_options.add_argument("--window-size=1920,1080")
        
        # El driver: primero el del SISTEMA, con el path configurable.
        # Antes se usaba SIEMPRE ChromeDriverManager(...).install(), que
        # DESCARGA Chromium en cada arranque: en Render free (disco efimero)
        # eso es un download de ~150 MB en cada deploy y en cada check que
        # pide captcha, y se comia el presupuesto entero. Con el driver del
        # sistema (apt-get install chromium chromium-driver) no hay descarga.
        driver_path = os.environ.get("CHROMEDRIVER_PATH", "").strip()
        if driver_path and os.path.exists(driver_path):
            service = Service(driver_path)
        elif os.environ.get("CAPTCHA_AUTO_DRIVER", "").strip().lower() in ("1", "true", "yes", "on"):
            from webdriver_manager.core.os_manager import ChromeType
            service = Service(ChromeDriverManager(chrome_type=ChromeType.CHROMIUM).install())
        else:
            service = Service()
        self.driver = webdriver.Chrome(service=service, options=chrome_options)
        # El stealth tiene que instalarse ANTES de la primera navegacion:
        # antes se ejecutaba despues, cuando la pagina ya habia corrido con
        # navigator.webdriver = true (o sea, no hacia nada). Por CDP se
        # inyecta en CADA documento nuevo.
        try:
            self.driver.execute_cdp_cmd(
                "Page.addScriptToEvaluateOnNewDocument",
                {"source": "Object.defineProperty(navigator, 'webdriver', "
                           "{get: () => undefined});"})
        except Exception as e:
            print(f"⚠️ No se pudo aplicar el stealth por CDP: {e}")
        
    def solve_with_browser(self, shop_url, timeout=60):
        """
        Solve captcha using real browser
        Returns captcha token and session cookies
        """
        try:
            if not self.driver:
                self.setup_driver()
            
            # El timeout tiene que APLICARSE: driver.get() con el page load
            # timeout default (300s) puede colgarse y tumbar al worker de
            # gunicorn. El parametro timeout antes no se usaba para nada.
            try:
                self.driver.set_page_load_timeout(timeout)
                self.driver.set_script_timeout(timeout)
            except Exception:
                pass

            # Go to checkout page
            checkout_url = f"{shop_url}/checkout"
            print(f"🌐 Opening checkout: {checkout_url}")
            self.driver.get(checkout_url, timeout=timeout)
            
            # Wait for page to load
            time.sleep(3)
            
            # Check if captcha is present
            captcha_present = False
            
            # Look for reCAPTCHA
            try:
                recaptcha_frame = self.driver.find_element(By.CSS_SELECTOR, "iframe[src*='recaptcha']")
                if recaptcha_frame:
                    captcha_present = True
                    print("🎯 reCAPTCHA detected")
            except:
                pass
            
            # Look for hCaptcha
            try:
                hcaptcha_element = self.driver.find_element(By.CSS_SELECTOR, ".h-captcha")
                if hcaptcha_element:
                    captcha_present = True
                    print("🎯 hCaptcha detected")
            except:
                pass
            
            if not captcha_present:
                print("✅ No captcha found on page")
                # Just get the page cookies
                cookies = self.driver.get_cookies()
                for cookie in cookies:
                    self.session.cookies.set(cookie['name'], cookie['value'])
                return {"success": True, "token": None, "cookies": cookies}
            
            # Esperar a que aparezca el token (en vez de dormir 5s fijos: con
            # un timeout real se gana tiempo y no se espera al pedo).
            print("⏳ Waiting for captcha...")
            try:
                WebDriverWait(self.driver, timeout).until(
                    EC.presence_of_element_located(
                        (By.CSS_SELECTOR, "textarea#g-recaptcha-response")))
            except Exception:
                pass
            
            # Get captcha token from page
            captcha_token = self.get_captcha_token()
            
            if captcha_token:
                print(f"✅ Captcha solved! Token: {captcha_token[:30]}...")
                
                # Get all cookies
                cookies = self.driver.get_cookies()
                for cookie in cookies:
                    self.session.cookies.set(cookie['name'], cookie['value'])
                
                return {
                    "success": True,
                    "token": captcha_token,
                    "cookies": cookies,
                    "session": self.session
                }
            else:
                print("⚠️ Could not get captcha token")
                return {"success": False, "error": "No token extracted"}
                
        except Exception as e:
            print(f"❌ Browser solver error: {e}")
            return {"success": False, "error": str(e)}
    
    def get_captcha_token(self):
        """Extract captcha token from page.

        El token de reCAPTCHA NO esta en localStorage ni en una variable del
        window: vive en el textarea oculto #g-recaptcha-response (que Google
        rellena solo cuando el reto se resuelve), o se pide a la API de
        Google con grecaptcha.getResponse().

        Antes se buscaba en localStorage / window.captchaToken / el page
        source / #recaptcha-token: NINGUNO de esos es donde esta el token,
        asi que el solver NUNCA lo encontraba aunque el navegador hubiera
        resuelto el captcha. Por eso el solver "no servia".
        """
        try:
            # 1) El textarea que Google rellena solo (reCAPTCHA v2 invisible)
            for selector in ("textarea#g-recaptcha-response",
                             "textarea[name='g-recaptcha-response']",
                             "input[name='g-recaptcha-response']"):
                try:
                    el = self.driver.find_element(By.CSS_SELECTOR, selector)
                    value = (el.get_attribute("value") or "").strip()
                    if value and len(value) > 10:
                        return value
                except Exception:
                    continue

            # 2) La API de Google ya cargada en la pagina
            try:
                token = self.driver.execute_script(
                    "return (window.grecaptcha && grecaptcha.getResponse) "
                    "? grecaptcha.getResponse() : null;")
                if token and len(token) > 10:
                    return token
            except Exception:
                pass

            # 3) hCaptcha
            for selector in ("textarea[name='h-captcha-response']",
                             "input[name='h-captcha-response']"):
                try:
                    el = self.driver.find_element(By.CSS_SELECTOR, selector)
                    value = (el.get_attribute("value") or "").strip()
                    if value and len(value) > 10:
                        return value
                except Exception:
                    continue

            # 4) Fallbacks antiguos (a veces la pagina los expone)
            try:
                token = self.driver.execute_script(
                    "return localStorage.getItem('_captcha_token');")
                if token and len(token) > 10:
                    return token
            except Exception:
                pass

            page_source = self.driver.page_source
            token_match = re.search(r'"recaptchaToken"\s*:\s*"([^"]+)"', page_source)
            if token_match:
                return token_match.group(1)

            return None
        except Exception as e:
            print(f"Token extraction error: {e}")
            return None
    
    def close(self):
        """Close browser"""
        if self.driver:
            self.driver.quit()
            self.driver = None


# Test function
if __name__ == "__main__":
    solver = BrowserCaptchaSolver(headless=False)
    
    try:
        result = solver.solve_with_browser("https://eternal-tattoo-supply.myshopify.com")
        print(f"\nResult: {result}")
    finally:
        solver.close()
