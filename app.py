# app.py
import os
import requests
import pandas as pd
from urllib.parse import urlparse
from time import sleep
from pathlib import Path
from dotenv import load_dotenv
import openai
import json
import re

# -------------------------------
# CONFIGURATION
# -------------------------------
load_dotenv()  # load SERPAPI_API_KEY and OPENAI_API_KEY from .env
SERPAPI_API_KEY = os.getenv("SERPAPI_API_KEY")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")

# Initialize OpenAI client (updated for newer versions)
client = openai.OpenAI(api_key=OPENAI_API_KEY)

NUM_COMPETITORS = 10
NUM_PAGES_PER_COMPANY = 4  # home, pricing, features/solutions, about/case studies
OUTPUT_DIR = Path("outputs")
RAW_DIR = OUTPUT_DIR / "raw"
OUTPUT_DIR.mkdir(exist_ok=True)
RAW_DIR.mkdir(exist_ok=True)


# -------------------------------
# 1️⃣ Discover competitors
# -------------------------------
def discover_competitors(query, num_results=10, max_pages=3):
    """
    Discover competitors using SERP API.
    Returns list of unique domains.
    """
    if not SERPAPI_API_KEY:
        raise ValueError("SERPAPI_API_KEY not found in environment variables")
    
    domains = set()
    seen_queries = set()
    
    # Create variations of the search query
    queries_to_try = [
        query,
        f"{query} software",
        f"{query} platform",
        f"{query} company",
        f"{query} competitors",
        f"best {query} tools"
    ]

    for q in queries_to_try:
        if q in seen_queries or len(domains) >= num_results:
            break
        seen_queries.add(q)
        
        print(f"Searching for: {q}")
        
        for page in range(max_pages):
            try:
                params = {
                    "engine": "google",
                    "q": q,
                    "num": 10,
                    "start": page * 10,
                    "api_key": SERPAPI_API_KEY
                }
                
                response = requests.get("https://serpapi.com/search.json", params=params, timeout=30)
                response.raise_for_status()
                resp_json = response.json()
                
                # Extract domains from organic results
                for result in resp_json.get("organic_results", []):
                    url = result.get("link")
                    if url:
                        parsed_url = urlparse(url)
                        domain = parsed_url.netloc.replace("www.", "").lower()
                        
                        # Filter out non-company domains
                        if domain and not any(skip in domain for skip in 
                                            ['wikipedia.org', 'linkedin.com', 'facebook.com', 
                                             'twitter.com', 'youtube.com', 'github.com',
                                             'stackoverflow.com', 'reddit.com']):
                            domains.add(domain)
                            
                        if len(domains) >= num_results:
                            break
                
                # Add related searches for more comprehensive discovery
                for related in resp_json.get("related_searches", []):
                    related_query = related.get("query")
                    if related_query and related_query not in seen_queries:
                        queries_to_try.append(related_query)
                
                sleep(1)  # Rate limiting
                
                if len(domains) >= num_results:
                    break
                    
            except Exception as e:
                print(f"Error searching for '{q}', page {page}: {e}")
                continue

    return list(domains)[:num_results]


# -------------------------------
# 2️⃣ Take HTML snapshots
# -------------------------------
def snapshot_domains(domains, pages=None):
    """
    Take snapshots of key pages for each domain.
    Returns mapping of domain -> list of saved file paths.
    """
    if pages is None:
        pages = [
            "/",
            "/pricing", 
            "/features", 
            "/solutions",
            "/about",
            "/case-studies"
        ]
    
    snapshot_map = {}
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
    }
    
    for domain in domains:
        print(f"Snapshotting {domain}...")
        snapshot_map[domain] = []
        
        for page_path in pages:
            url = f"https://{domain}{page_path}"
            try:
                response = requests.get(url, headers=headers, timeout=15)
                
                # Only save if we got a successful response
                if response.status_code == 200:
                    # Create safe filename
                    page_name = page_path.strip('/').replace('/', '-') or 'home'
                    filename = RAW_DIR / f"{domain.replace('.', '-')}-{page_name}.html"
                    
                    with open(filename, "w", encoding="utf-8", errors='ignore') as f:
                        f.write(response.text)
                    
                    snapshot_map[domain].append(str(filename))
                    print(f"  ✓ Saved {url}")
                else:
                    print(f"  ✗ Failed {url} (Status: {response.status_code})")
                    
                sleep(2)  # Be respectful with requests
                
            except Exception as e:
                print(f"  ✗ Failed to fetch {url}: {e}")
                continue
    
    return snapshot_map


# -------------------------------
# 3️⃣ Normalize to CSV
# -------------------------------
def extract_text_from_html(html_content):
    """Simple HTML text extraction"""
    # Remove script and style elements
    html_content = re.sub(r'<script[^>]*>.*?</script>', '', html_content, flags=re.DOTALL | re.IGNORECASE)
    html_content = re.sub(r'<style[^>]*>.*?</style>', '', html_content, flags=re.DOTALL | re.IGNORECASE)
    
    # Remove HTML tags
    text = re.sub(r'<[^>]+>', ' ', html_content)
    
    # Clean up whitespace
    text = ' '.join(text.split())
    
    # Limit text length for LLM processing (approx 8000 chars)
    return text[:8000]

def normalize_to_csv(snapshot_map, output_file=None):
    """
    Use LLM to extract structured data from HTML snapshots.
    """
    if output_file is None:
        output_file = OUTPUT_DIR / "competitors.csv"
    
    if not OPENAI_API_KEY:
        raise ValueError("OPENAI_API_KEY not found in environment variables")
    
    rows = []
    
    for company, files in snapshot_map.items():
        if not files:  # Skip if no files were captured
            continue
            
        print(f"Processing {company}...")
        
        try:
            # Combine text from all HTML files for this company
            combined_text = ""
            for file_path in files:
                try:
                    with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
                        html_content = f.read()
                        text_content = extract_text_from_html(html_content)
                        combined_text += f"\n=== {Path(file_path).name} ===\n{text_content}\n"
                except Exception as e:
                    print(f"  Error reading {file_path}: {e}")
                    continue
            
            if not combined_text.strip():
                print(f"  No content found for {company}")
                continue
            
            # Create prompt for LLM
            prompt = f"""
Analyze the following website content for {company} and extract information in the exact JSON format shown below.
If information is not available, use empty string "".

Website content:
{combined_text}

Please respond with ONLY a valid JSON object in this format:
{{
    "one_line": "Brief one-line description of what this company does",
    "pricing_model": "How they price their service (e.g., subscription, per-transaction, freemium)",
    "plans": "List of pricing plans or tiers they offer",
    "top_features": "Key features or capabilities they highlight",
    "target_segment": "Who their target customers are",
    "geography": "Geographic markets they serve",
    "notable_clients": "Any notable customers or case studies mentioned",
    "usp": "Their unique selling proposition or competitive advantage"
}}
"""

            # Call OpenAI API
            response = client.chat.completions.create(
                model="gpt-3.5-turbo",
                messages=[{"role": "user", "content": prompt}],
                temperature=0,
                max_tokens=1000
            )
            
            response_content = response.choices[0].message.content.strip()
            
            # Try to parse JSON response
            try:
                # Extract JSON from response (in case there's extra text)
                json_match = re.search(r'\{.*\}', response_content, re.DOTALL)
                if json_match:
                    json_str = json_match.group()
                    json_data = json.loads(json_str)
                else:
                    raise ValueError("No JSON found in response")
                
            except (json.JSONDecodeError, ValueError) as e:
                print(f"  Failed to parse JSON for {company}: {e}")
                # Use default empty values
                json_data = {
                    "one_line": "",
                    "pricing_model": "",
                    "plans": "",
                    "top_features": "",
                    "target_segment": "",
                    "geography": "",
                    "notable_clients": "",
                    "usp": ""
                }
            
            # Create row
            row = {
                "company": company,
                **json_data,
                "evidence_urls": '; '.join(files)
            }
            rows.append(row)
            
        except Exception as e:
            print(f"  Failed to process {company}: {e}")
            # Add row with empty data
            row = {
                "company": company,
                "one_line": "",
                "pricing_model": "",
                "plans": "",
                "top_features": "",
                "target_segment": "",
                "geography": "",
                "notable_clients": "",
                "usp": "",
                "evidence_urls": '; '.join(files)
            }
            rows.append(row)
    
    # Create DataFrame and save
    df = pd.DataFrame(rows)
    df.to_csv(output_file, index=False)
    print(f"✓ Saved competitor data to {output_file}")
    return output_file


# -------------------------------
# 4️⃣ Build brief
# -------------------------------
def build_brief(csv_path, brief_path=None):
    """
    Generate a Saturday Brief from the competitor analysis.
    """
    if brief_path is None:
        brief_path = OUTPUT_DIR / "brief.md"
    
    df = pd.read_csv(csv_path)
    
    # Sort by quality of data (companies with more complete info first)
    df['completeness_score'] = (
        df['one_line'].str.len().fillna(0) +
        df['usp'].str.len().fillna(0) +
        df['top_features'].str.len().fillna(0)
    )
    df = df.sort_values('completeness_score', ascending=False)
    
    with open(brief_path, "w", encoding="utf-8") as f:
        f.write("# Saturday Brief - Competitor Analysis\n\n")
        
        # Top 10 competitors
        f.write("## Top 10 Competitors\n\n")
        for i, row in df.head(10).iterrows():
            one_line = row['one_line'] if pd.notna(row['one_line']) and row['one_line'] else "Company in the space"
            f.write(f"{i+1}. **{row['company']}**: {one_line}\n")
        
        f.write("\n")
        
        # 3 things to copy (from top performers)
        f.write("## 3 Things to Copy\n\n")
        top_companies = df.head(3)
        for i, row in top_companies.iterrows():
            usp = row['usp'] if pd.notna(row['usp']) and row['usp'] else "Unique positioning in market"
            features = row['top_features'] if pd.notna(row['top_features']) and row['top_features'] else "Key features"
            f.write(f"**{row['company']}**:\n")
            f.write(f"- USP: {usp}\n")
            f.write(f"- Key Features: {features}\n")
            f.write(f"- Evidence: {row['evidence_urls']}\n\n")
        
        # 3 things to avoid (from companies with less compelling positioning)
        f.write("## 3 Things to Avoid\n\n")
        bottom_companies = df.tail(3)
        for i, row in bottom_companies.iterrows():
            pricing = row['pricing_model'] if pd.notna(row['pricing_model']) and row['pricing_model'] else "Unclear pricing"
            positioning = row['usp'] if pd.notna(row['usp']) and row['usp'] else "Unclear positioning"
            f.write(f"**{row['company']}**:\n")
            f.write(f"- Pricing Issues: {pricing}\n")
            f.write(f"- Positioning Issues: {positioning}\n")
            f.write(f"- Evidence: {row['evidence_urls']}\n\n")
        
        # Summary statistics
        f.write("## Analysis Summary\n\n")
        f.write(f"- Total competitors analyzed: {len(df)}\n")
        f.write(f"- Companies with pricing info: {df['pricing_model'].notna().sum()}\n")
        f.write(f"- Companies with clear USP: {df['usp'].notna().sum()}\n")
    
    print(f"✓ Brief saved to {brief_path}")
    return brief_path


# -------------------------------
# MAIN
# -------------------------------
def main():
    """Main execution function"""
    print("🚀 Competitor Pipeline Starting...\n")
    
    # Validate environment variables
    if not SERPAPI_API_KEY:
        print("❌ Error: SERPAPI_API_KEY not found in environment variables")
        print("Please add your SERP API key to .env file")
        return
    
    if not OPENAI_API_KEY:
        print("❌ Error: OPENAI_API_KEY not found in environment variables")
        print("Please add your OpenAI API key to .env file")
        return
    
    # Get user input
    query = input("Enter a domain/market query (e.g., 'textile recycling SaaS'): ").strip()
    if not query:
        print("❌ Please provide a valid query")
        return
    
    try:
        # Step 1: Discover competitors
        print(f"\n[1/4] 🔍 Discovering competitors for: '{query}'")
        domains = discover_competitors(query, NUM_COMPETITORS)
        
        if not domains:
            print("❌ No competitors found. Try a different query.")
            return
        
        print(f"✓ Found {len(domains)} domains: {', '.join(domains)}")
        
        # Step 2: Take snapshots
        print(f"\n[2/4] 📸 Taking HTML snapshots...")
        snapshot_map = snapshot_domains(domains)
        
        total_snapshots = sum(len(files) for files in snapshot_map.values())
        print(f"✓ Captured {total_snapshots} page snapshots")
        
        # Step 3: Normalize data
        print(f"\n[3/4] 🤖 Analyzing content with LLM...")
        csv_path = normalize_to_csv(snapshot_map)
        
        # Step 4: Build brief
        print(f"\n[4/4] 📋 Building Saturday Brief...")
        brief_path = build_brief(csv_path)
        
        print(f"\n✅ Pipeline completed successfully!")
        print(f"📁 Outputs available in: {OUTPUT_DIR}")
        print(f"   - Raw HTML: {RAW_DIR}")
        print(f"   - Competitor data: {csv_path}")
        print(f"   - Brief: {brief_path}")
        
    except Exception as e:
        print(f"❌ Pipeline failed: {e}")
        raise


if __name__ == "__main__":
    main()