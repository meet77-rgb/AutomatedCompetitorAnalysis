# AutomatedCompetitorAnalysis

This script automates the process of performing competitive analysis. Given a market query (e.g., "waste collection management India"), it discovers competitors, scrapes their websites, uses an LLM to extract key business information, and generates a summary brief in markdown.

Key Features
Competitor Discovery: Uses the SERP API to find top competitors from Google search results for a given query.

Web Scraping: Downloads HTML snapshots of key pages (home, pricing, features, about, etc.) for each competitor and saves them locally.

LLM-Powered Analysis: Leverages OpenAI's gpt-3.5-turbo to parse unstructured website text into structured data like pricing models, key features, target customers, and unique selling propositions (USPs).

Automated Briefing: Generates a brief.md file summarizing the competitive landscape, highlighting "Things to Copy" from top performers and "Things to Avoid" from laggards.

Workflow
Discover: The script takes a user query and uses the SERP API to compile a list of competitor domains.

Snapshot: It visits key pages for each domain (e.g., /pricing, /features) and saves their raw HTML content to the outputs/raw/ directory.

Analyze & Normalize: The text from the HTML files is fed to an LLM, which extracts structured information. This data is compiled into an outputs/competitors.csv file.

Summarize: The script reads the CSV, analyzes the structured data, and generates a final outputs/brief.md file with a top-10 list and actionable insights.
