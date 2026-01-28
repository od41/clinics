import csv
import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin
import re
from typing import List, Dict
import time

class ClinicScraper:
    def __init__(self):
        self.base_url = "https://web.archive.org/web/20250708180027/https://www.myfootdr.com.au"
        self.clinics_page = f"{self.base_url}/our-clinics/"
        self.clinics_data = []
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        })

    def get_page(self, url: str, max_retries: int = 3, retry_delay: int = 5) -> BeautifulSoup:
        """Fetch and parse a page with retry logic for 503 errors"""
        for attempt in range(max_retries):
            try:
                response = self.session.get(url, timeout=10)
                response.raise_for_status()
                return BeautifulSoup(response.content, 'html.parser')
            except requests.exceptions.HTTPError as e:
                # Check if it's a 503 error
                if '503' in str(e) and attempt < max_retries - 1:
                    print(f"  503 error (attempt {attempt + 1}/{max_retries}), retrying in {retry_delay} seconds...")
                    time.sleep(retry_delay)
                    # Increase delay for next attempt (exponential backoff)
                    retry_delay = retry_delay * 1.5
                    continue
                else:
                    print(f"Error fetching {url}: {e}")
                    return None
            except Exception as e:
                print(f"Error fetching {url}: {e}")
                return None
        
        print(f"Failed to fetch {url} after {max_retries} attempts")
        return None

    def get_state_links(self) -> List[tuple]:
        """Extract all state/region links from the clinics page"""
        soup = self.get_page(self.clinics_page)
        if not soup:
            return []

        state_links = []
        
        # Find the main content area and look for state links
        # Based on the HTML provided, the regions are in articles within a div with class 'featured-posts'
        featured_posts = soup.find('div', class_='featured-posts')
        if featured_posts:
            for article in featured_posts.find_all('article'):
                link = article.find('a', href=True)
                if link:
                    href = link.get('href', '')
                    # Get the title from the h3 tag if available
                    h3 = article.find('h3')
                    text = h3.get_text(strip=True) if h3 else link.get_text(strip=True)
                    
                    if '/regions/' in href:
                        full_url = urljoin(self.base_url, href)
                        state_links.append((text, full_url))
        
        # If featured_posts not found, fallback to previous logic but with stricter filtering
        if not state_links:
            main_content = soup.find('main') or soup.find('div', class_='content') or soup
            for link in main_content.find_all('a', href=True):
                href = link.get('href', '')
                text = link.get_text(strip=True)
                
                # Filter for actual region pages
                if '/our-clinics/regions/' in href:
                    if text and len(text) > 2 and 'read more' not in text.lower():
                        full_url = urljoin(self.base_url, href)
                        state_links.append((text, full_url))
        
        # Remove duplicates while preserving order
        seen = set()
        unique_states = []
        for text, url in state_links:
            if url not in seen:
                seen.add(url)
                unique_states.append((text, url))
        
        print(f"DEBUG: Found {len(unique_states)} state links:")
        for text, url in unique_states:
            print(f"  - {text}: {url}")
        
        return unique_states

    def clean_text(self, text: str) -> str:
        """Remove unwanted UI elements and clean text"""
        if not text:
            return ''
        
        # Remove common UI elements (case insensitive)
        ui_elements = [
            'Book here', 'View map', 'Call now', 'Click here', 
            'Learn more', 'Read more', 'Get directions', 'clinics'
        ]
        
        for element in ui_elements:
            # Case insensitive replacement
            text = re.sub(re.escape(element), '', text, flags=re.IGNORECASE)
        
        # Remove patterns like "31 clinics", "5 clinics"
        text = re.sub(r'\d+\s+clinics?', '', text, flags=re.IGNORECASE)
        
        # Remove multiple commas and spaces
        text = re.sub(r',\s*,+', ',', text)  # Remove multiple commas
        text = re.sub(r'\s+', ' ', text)      # Remove multiple spaces
        text = text.strip(', ')               # Remove leading/trailing commas and spaces
        
        return text

    def is_valid_clinic_name(self, name: str) -> bool:
        """Check if the extracted name is a valid clinic name"""
        if not name or len(name) < 3:
            return False
        
        # Exclude common non-clinic names
        invalid_patterns = [
            r'^\d+\s+clinics?$',  # "31 clinics", "5 clinics"
            r'^(local\s+)?news$',
            r'footwear\s+brands',
            r'what\s+are',
            r'preventing\s+falls',
            r'do\s+you\s+have',
            r'book\s+here',
            r'view\s+map',
            r'call\s+now',
        ]
        
        for pattern in invalid_patterns:
            if re.match(pattern, name, re.IGNORECASE):
                return False
        
        return True

    def extract_clinic_info(self, clinic_element, page_soup=None) -> Dict:
        """Extract clinic information from a clinic card/element"""
        data = {
            'Name of Clinic': '',
            'Address': '',
            'Email': '',
            'Phone': '',
            'Services': ''
        }

        try:
            # Use page_soup for broader context if available (it often contains the full page)
            # Otherwise use clinic_element which might be a card or a container
            search_context = page_soup if page_soup else clinic_element

            # 1. Extract Name
            # Primary: Look for h1 with itemprop or entry-title class (typical for clinic pages)
            name_elem = search_context.find(['h1', 'h2', 'h3'], class_=re.compile(r'entry-title|clinic-name'))
            if not name_elem:
                name_elem = search_context.find(['h1', 'h2', 'h3'], itemprop="name headline")
            
            if name_elem:
                data['Name of Clinic'] = self.clean_text(name_elem.get_text(strip=True))
            
            # Fallback for name if still empty
            if not data['Name of Clinic']:
                name_selectors = [('h1', {}), ('h2', {}), ('h3', {}), ('strong', {}), ('b', {})]
                for tag, attrs in name_selectors:
                    elem = clinic_element.find(tag, attrs)
                    if elem:
                        name = self.clean_text(elem.get_text(strip=True))
                        if self.is_valid_clinic_name(name):
                            data['Name of Clinic'] = name
                            break

            # 2. Extract Address
            address_div = search_context.find('div', class_='address')
            if address_div:
                # The address often contains an icon span like <span class="i-heartxp">i</span>
                # and then the address text. We want to clean this.
                address_text = address_div.get_text(separator=' ', strip=True)
                # Remove common icon characters if they appear at the start (e.g., 'i', 'V', 'j')
                # In the provided HTML, it's <span class="i-heartxp">i</span>
                address_text = re.sub(r'^[a-zA-Z]\s+', '', address_text)
                data['Address'] = address_text
            
            # Fallback for address - search for common patterns
            if not data['Address']:
                lines = [line.strip() for line in clinic_element.get_text(separator='\n').split('\n') if line.strip()]
                address_candidates = []
                for line in lines:
                    cleaned_line = self.clean_text(line)
                    if not cleaned_line or len(cleaned_line) < 5:
                        continue
                    if any(x in cleaned_line.lower() for x in ['book', 'view', 'call', 'click', 'get directions']):
                        continue
                    if re.search(r'^\d+\s+[A-Z]', cleaned_line) or re.search(r'[A-Z]{2,3}\s\d{4}$', cleaned_line):
                        address_candidates.append(cleaned_line)
                if address_candidates:
                    data['Address'] = ', '.join(list(dict.fromkeys(address_candidates)))

            # 3. Extract Email
            email_elem = search_context.find('a', href=re.compile(r'^mailto:'))
            if email_elem:
                data['Email'] = email_elem.get('href').replace('mailto:', '').split('?')[0]
            else:
                email_match = re.search(r'[\w\.-]+@[\w\.-]+\.\w+', search_context.get_text())
                if email_match:
                    data['Email'] = email_match.group(0)

            # 4. Extract Phone
            # Look for tel: links
            phone_links = search_context.find_all('a', href=re.compile(r'^tel:'))
            if phone_links:
                # If multiple, the last one is often the direct clinic number in the metabox
                data['Phone'] = phone_links[-1].get('href').replace('tel:', '').strip()
            
            if not data['Phone']:
                # Look for the span with 'U' icon which often precedes phone numbers
                phone_icon = search_context.find('span', string='U')
                if phone_icon and phone_icon.parent:
                    phone_text = phone_icon.parent.get_text(strip=True).replace('U', '').strip()
                    if re.search(r'\d', phone_text):
                        data['Phone'] = phone_text
            
            if not data['Phone']:
                phone_patterns = [
                    r'\(0\d\)\s?\d{4}\s?\d{4}',
                    r'0\d\s?\d{4}\s?\d{4}',
                    r'\+61\s?\d\s?\d{4}\s?\d{4}'
                ]
                for pattern in phone_patterns:
                    phone_match = re.search(pattern, search_context.get_text())
                    if phone_match:
                        data['Phone'] = phone_match.group(0)
                        break

            # 5. Extract Services
            services = []
            # Specific selector for services in the new 2020 layout
            service_container = search_context.find('div', class_='clinic-2020-services')
            if service_container:
                service_elems = service_container.find_all('h3')
                for s in service_elems:
                    services.append(s.get_text(strip=True))
            
            # Fallback for services - search for keywords in the whole text
            if not services:
                service_keywords = [
                    'Orthotics', 'Ingrown Toenails', 'Podiatry', 'Surgical', 
                    'Gait Analysis', 'Footcare', 'Laser', 'Diabetic', 'Custom',
                    'Children', 'Sports', 'Clinical', 'Biomechanical', 'NDIS'
                ]
                text_content = search_context.get_text().lower()
                for keyword in service_keywords:
                    if keyword.lower() in text_content:
                        services.append(keyword)
            
            if services:
                # Remove duplicates while preserving order
                data['Services'] = ', '.join(list(dict.fromkeys(services)))

            # Final validation
            if not data['Name of Clinic'] or not self.is_valid_clinic_name(data['Name of Clinic']):
                return None
            
            # Clean all fields
            for key in data:
                if isinstance(data[key], str):
                    data[key] = self.clean_text(data[key])
            
            return data

        except Exception as e:
            print(f"Error extracting clinic info: {e}")
            return None

    def scrape_state_clinics(self, state_url: str) -> List[Dict]:
        """Scrape all clinics from a state page"""
        soup = self.get_page(state_url)
        if not soup:
            return []

        clinics = []
        
        # First, try to find the specific "regional-clinics" table from the provided HTML
        regional_table = soup.find('div', class_='regional-clinics')
        if regional_table:
            # In this structure, each clinic is an 'a' tag with class 'feature-button'
            clinic_links = regional_table.find_all('a', class_='feature-button')
            for link in clinic_links:
                clinic_info = self.extract_clinic_info(link, soup)
                if clinic_info and clinic_info.get('Name of Clinic'):
                    # If this is just a link list, we MUST follow the link to get details
                    # check if we're missing all contact info
                    if not any([clinic_info.get('Address'), clinic_info.get('Phone'), clinic_info.get('Email')]):
                        href = link.get('href')
                        if href:
                            clinic_url = urljoin(self.base_url, href)
                            print(f"    Fetching details for: {clinic_info['Name of Clinic']}")
                            clinic_soup = self.get_page(clinic_url)
                            if clinic_soup:
                                # On clinic pages, the info is usually in the main content area
                                # We'll pass the whole page soup as the element
                                details = self.extract_clinic_info(clinic_soup, clinic_soup)
                                if details:
                                    # Update our info with what we found on the subpage
                                    for key in ['Address', 'Email', 'Phone', 'Services']:
                                        if details.get(key):
                                            clinic_info[key] = details[key]
                    
                    clinics.append(clinic_info)
            
            if clinics:
                return clinics

        # Fallback to the original heuristic-based approach
        main_content = soup.find('main') or soup.find('div', class_='content') or soup
        
        # Common clinic container patterns
        clinic_containers = []
        
        # Try various container selectors
        possible_selectors = [
            ('div', lambda x: x and any(term in x.lower() for term in ['clinic', 'card', 'item', 'listing', 'location']) if x else False),
            ('article', {}),
            ('li', {}),
            ('div', lambda x: x and 'container' in x.lower() if x else False),
        ]
        
        for tag, class_filter in possible_selectors:
            if class_filter:
                containers = main_content.find_all(tag, class_=class_filter)
            else:
                containers = main_content.find_all(tag)
            
            if containers:
                clinic_containers = containers
                break
        
        # Extract clinic info from containers
        for container in clinic_containers:
            # Skip containers that are too large or too small
            text = container.get_text()
            if len(text) < 10 or len(text) > 5000:
                continue
            
            clinic_info = self.extract_clinic_info(container, soup)
            if clinic_info and clinic_info.get('Name of Clinic'):
                # For general patterns, we still want some contact info to avoid garbage
                has_contact_info = any([
                    clinic_info.get('Address'),
                    clinic_info.get('Phone'),
                    clinic_info.get('Email')
                ])
                
                if has_contact_info:
                    clinics.append(clinic_info)

        return clinics

    def scrape_all_clinics(self):
        """Main scraping method"""
        print("Fetching main clinics page...")
        states = self.get_state_links()
        
        print(f"\nFound {len(states)} states/regions to scrape\n")
        
        for idx, (state_text, state_url) in enumerate(states, 1):
            print(f"[{idx}/{len(states)}] Scraping region: {state_text}")
            print(f"  URL: {state_url}")
            clinics = self.scrape_state_clinics(state_url)
            print(f"  Found {len(clinics)} clinics")
            
            for clinic in clinics:
                print(f"    - {clinic['Name of Clinic']}")
            
            self.clinics_data.extend(clinics)
            
            # Save after each region
            self.save_to_csv('data/clinics.csv')
            print(f"  ✓ Updated CSV ({len(self.clinics_data)} total clinics so far)\n")
            # return after first region for testing
            break

        return self.clinics_data

    def save_to_csv(self, filename: str = 'data/clinics.csv', verbose: bool = False):
        """Save scraped data to CSV file"""
        if not self.clinics_data:
            if verbose:
                print("\nNo clinic data to save")
            return

        try:
            with open(filename, 'w', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=[
                    'Name of Clinic',
                    'Address',
                    'Email',
                    'Phone',
                    'Services'
                ])
                writer.writeheader()
                writer.writerows(self.clinics_data)
            
            if verbose:
                print(f"\n✓ Saved {len(self.clinics_data)} clinics to {filename}")
        except Exception as e:
            print(f"Error saving CSV: {e}")

    def run(self):
        """Run the scraper"""
        print("=" * 60)
        print("Starting My FootDr Clinic Scraper")
        print("=" * 60 + "\n")
        
        self.scrape_all_clinics()
        self.save_to_csv('data/clinics.csv', verbose=True)
        
        print("\n" + "=" * 60)
        print("Scraping complete!")
        print("=" * 60)


if __name__ == '__main__':
    scraper = ClinicScraper()
    scraper.run()
