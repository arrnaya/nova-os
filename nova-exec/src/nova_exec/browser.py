"""Browser automation agent using Playwright."""

from typing import Optional, Any
from playwright.async_api import async_playwright, Browser, Page, BrowserContext


class BrowserAgent:
    """Playwright-based browser automation agent.

    Provides primitives for web navigation, form filling, search, and content extraction.
    The browser runs in visible mode (headless=False) so the user can observe actions.
    """

    def __init__(self) -> None:
        """Initialize the browser agent without starting a browser."""
        self.browser: Optional[Browser] = None
        self.page: Optional[Page] = None
        self.context: Optional[BrowserContext] = None
        self._playwright: Optional[Any] = None

    async def start(self) -> None:
        """Launch the browser and create a new page."""
        self._playwright = await async_playwright().start()
        self.browser = await self._playwright.chromium.launch(
            headless=False,  # Visible browser so user can see actions
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        self.context = await self.browser.new_context(
            viewport={"width": 1440, "height": 900},
            user_agent=(
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            ),
        )
        self.page = await self.context.new_page()

    async def ensure_started(self) -> None:
        """Start the browser if it hasn't been started yet."""
        if self.browser is None:
            await self.start()

    async def navigate(self, url: str) -> str:
        """Navigate to a URL and return the page HTML content.

        Args:
            url: The URL to navigate to.

        Returns:
            Page HTML content as a string.
        """
        await self.ensure_started()
        if self.page is None:
            raise RuntimeError("Browser page not initialized")

        await self.page.goto(url, wait_until="networkidle", timeout=30000)
        return await self.page.content()

    async def search(self, query: str) -> list[dict[str, Optional[str]]]:
        """Search DuckDuckGo and return top results.

        Args:
            query: Search query string.

        Returns:
            List of result dictionaries with 'title', 'url', and 'snippet' keys.
        """
        await self.ensure_started()
        if self.page is None:
            raise RuntimeError("Browser page not initialized")

        encoded_query = query.replace(" ", "+")
        await self.page.goto(
            f"https://duckduckgo.com/?q={encoded_query}",
            wait_until="networkidle",
            timeout=30000,
        )

        # Wait for results to appear
        try:
            await self.page.wait_for_selector(".result", timeout=10000)
        except Exception:
            return []

        results = await self.page.evaluate(
            """
            () => Array.from(document.querySelectorAll('.result')).slice(0, 5).map(r => ({
                title: r.querySelector('.result__title')?.innerText || '',
                url: r.querySelector('.result__url')?.innerText || '',
                snippet: r.querySelector('.result__snippet')?.innerText || ''
            }))
            """
        )
        return results

    async def fill_form(
        self, selectors_values: dict[str, str], submit_selector: Optional[str] = None
    ) -> bool:
        """Fill form fields and optionally submit.

        Args:
            selectors_values: Mapping of CSS selectors to values to fill.
            submit_selector: Optional CSS selector for a submit button to click.

        Returns:
            True if all fields were filled successfully.
        """
        await self.ensure_started()
        if self.page is None:
            raise RuntimeError("Browser page not initialized")

        for selector, value in selectors_values.items():
            try:
                await self.page.fill(selector, value, timeout=5000)
            except Exception:
                return False

        if submit_selector:
            await self.page.click(submit_selector, timeout=5000)

        return True

    async def extract_text(self, url: str) -> str:
        """Navigate to a URL and extract the main text content.

        Args:
            url: The URL to extract text from.

        Returns:
            Extracted text content (up to 5000 characters).
        """
        await self.ensure_started()
        if self.page is None:
            raise RuntimeError("Browser page not initialized")

        await self.page.goto(url, wait_until="domcontentloaded", timeout=30000)
        return await self.page.evaluate(
            """
            () => {
                const article = document.querySelector('article') || document.body;
                return (article.innerText || '').slice(0, 5000);
            }
            """
        )

    async def screenshot(self, path: str, full_page: bool = False) -> bool:
        """Take a screenshot of the current page.

        Args:
            path: File path to save the screenshot.
            full_page: Whether to capture the full scrollable page.

        Returns:
            True if the screenshot was saved successfully.
        """
        await self.ensure_started()
        if self.page is None:
            raise RuntimeError("Browser page not initialized")

        await self.page.screenshot(path=path, full_page=full_page)
        return True

    async def click(self, selector: str) -> bool:
        """Click an element on the page.

        Args:
            selector: CSS selector for the element to click.

        Returns:
            True if the element was found and clicked.
        """
        await self.ensure_started()
        if self.page is None:
            raise RuntimeError("Browser page not initialized")

        try:
            await self.page.click(selector, timeout=5000)
            return True
        except Exception:
            return False

    async def get_text(self, selector: str) -> str:
        """Get text content of an element.

        Args:
            selector: CSS selector for the element.

        Returns:
            Inner text of the element, or empty string if not found.
        """
        await self.ensure_started()
        if self.page is None:
            raise RuntimeError("Browser page not initialized")

        try:
            element = await self.page.query_selector(selector)
            if element:
                return await element.inner_text() or ""
        except Exception:
            pass
        return ""

    async def close(self) -> None:
        """Close the browser and clean up resources."""
        if self.browser:
            await self.browser.close()
            self.browser = None
            self.page = None
            self.context = None
        if self._playwright:
            await self._playwright.stop()
            self._playwright = None

    async def __aenter__(self) -> "BrowserAgent":
        """Async context manager entry."""
        await self.start()
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        """Async context manager exit."""
        await self.close()
