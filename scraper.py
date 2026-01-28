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
            # Get all text from the element
            text_content = clinic_element.get_text(strip=True)
            
            # Extract clinic name - usually in a heading or strong tag
            for tag in ['h2', 'h3', 'h4', 'strong', 'b']:
                name_elem = clinic_element.find(tag)
                if name_elem:
                    name = self.clean_text(name_elem.get_text(strip=True))
                    if self.is_valid_clinic_name(name):
                        data['Name of Clinic'] = name
                        break
            
            # If no name found, try to get it from a link
            if not data['Name of Clinic']:
                link = clinic_element.find('a')
                if link:
                    name = self.clean_text(link.get_text(strip=True))
                    if self.is_valid_clinic_name(name):
                        data['Name of Clinic'] = name

            # Extract email
            email_match = re.search(r'[\w\.-]+@[\w\.-]+\.\w+', text_content)
            if email_match:
                data['Email'] = email_match.group(0)

            # Extract phone number - Australian numbers
            phone_patterns = [
                r'\(07\)\s?\d{4}\s?\d{4}',  # (07) XXXX XXXX
                r'07\s?\d{4}\s?\d{4}',      # 07 XXXX XXXX
                r'\(\d{2}\)\s?\d{4}\s?\d{4}',  # (02/03/08) XXXX XXXX
                r'0\d\s?\d{4}\s?\d{4}',     # 0X XXXX XXXX
                r'\+61\s?\d\s?\d{4}\s?\d{4}',  # +61 X XXXX XXXX
            ]
            
            for pattern in phone_patterns:
                phone_match = re.search(pattern, text_content)
                if phone_match:
                    data['Phone'] = phone_match.group(0)
                    break

            # Extract address - split by newlines and look for address-like patterns
            lines = [line.strip() for line in clinic_element.get_text(separator='\n').split('\n') if line.strip()]
            
            address_candidates = []
            for line in lines:
                # Clean the line first
                cleaned_line = self.clean_text(line)
                if not cleaned_line or len(cleaned_line) < 5:
                    continue
                
                # Skip lines that are just UI elements or invalid
                if any(x in cleaned_line.lower() for x in ['book', 'view', 'call', 'click']):
                    continue
                
                # Look for lines with numbers and street names
                if re.search(r'^\d+\s+[A-Z][a-z\s]+(?:Street|St|Road|Rd|Avenue|Ave|Boulevard|Blvd|Lane|Ln|Drive|Dr|Way|Close|Court|Ct|Place|Pl|Building|Bldg|Terrace|Tce|Green|Way)', cleaned_line, re.IGNORECASE):
                    address_candidates.append(cleaned_line)
                # Also capture Australian suburbs/postcodes
                elif re.search(r'^[A-Z][a-z\s]+(?:\s\d{4})?$', cleaned_line) and len(cleaned_line) > 5 and len(cleaned_line) < 50:
                    address_candidates.append(cleaned_line)
            
            if address_candidates:
                # Remove duplicates while preserving order
                seen = set()
                unique_addresses = []
                for addr in address_candidates:
                    if addr not in seen:
                        seen.add(addr)
                        unique_addresses.append(addr)
                data['Address'] = ', '.join(unique_addresses)

            # Extract services - look for common service keywords
            services = []
            service_keywords = [
                'Orthotics', 'Ingrown Toenails', 'Podiatry', 'Surgical', 
                'Gait Analysis', 'Footcare', 'Orthotic', 'Laser', 'Custom',
                'Diabetic', 'Children', 'Sports', 'Clinical', 'Biomechanical'
            ]
            
            for keyword in service_keywords:
                if keyword.lower() in text_content.lower():
                    services.append(keyword)
            
            if services:
                data['Services'] = ', '.join(services)

            # Only return if we have at least a name and it's valid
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
        
        # Look for clinic containers - typically divs with specific classes
        main_content = soup.find('main') or soup.find('div', class_='content') or soup.find('div', class_='regional-clinics') or soup
        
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
            if len(text) < 20 or len(text) > 5000:
                continue
            
            clinic_info = self.extract_clinic_info(container, soup)
            if clinic_info and clinic_info.get('Name of Clinic'):
                # Ensure we have at least some contact info (address, phone, or email)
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
