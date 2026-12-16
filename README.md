# ✈️ TripWeaver AI – A Multi-Agent AI Travel Planner

**TripWeaver AI** is an AI-powered travel planning application built using Python, FastAPI, and LangGraph. It uses a multi-agent architecture to help users plan trips by generating travel itineraries, researching flights and hotels, estimating budgets, and providing travel recommendations.

The application coordinates multiple specialized AI agents to generate a structured travel plan based on the user's requirements.

🌐 **Live Demo:** https://tripweaver-ai-3je3.onrender.com

---

## 🚀 Features

- **AI-Powered Travel Planning:** Generates personalized travel plans based on user requirements.
- **Multi-Agent Architecture:** Uses six specialized AI agents coordinated through LangGraph.
- **Flight Research:** Retrieves flight information using AviationStack.
- **Hotel Research:** Uses Tavily for hotel-related web research.
- **Itinerary Generation:** Creates structured day-wise travel itineraries.
- **Budget Estimation:** Provides estimated travel expenses and budget breakdowns.
- **Travel Recommendations:** Provides useful travel tips and recommendations.
- **Persistent Conversations:** Uses PostgreSQL checkpointing to maintain conversation state.
- **Web Interface:** Provides a user-friendly interface built with HTML, CSS, and JavaScript.

---

## 🧠 Multi-Agent Architecture

TripWeaver AI uses six specialized agents that work together through a LangGraph workflow.

| Agent | Responsibility |
|---|---|
| Plan Agent | Understands the user's travel requirements and prepares the initial travel plan. |
| Flight Agent | Researches relevant flight information. |
| Hotel Agent | Searches for hotel information and accommodation options. |
| Itinerary Agent | Generates a day-wise travel itinerary. |
| Budget Agent | Estimates and organizes the travel budget. |
| Final Agent | Combines the results into a structured final travel plan. |

### Workflow

1. The user enters travel requirements through the web interface.
2. The Plan Agent processes the request.
3. The Flight Agent researches flight information.
4. The Hotel Agent researches accommodation options.
5. The Itinerary Agent prepares the travel schedule.
6. The Budget Agent estimates travel expenses.
7. The Final Agent combines the results and generates the final response.

---

## 🛠️ Technology Stack

| Technology | Purpose |
|---|---|
| Python 3.11 | Backend programming language |
| FastAPI | Backend web framework |
| LangGraph | Multi-agent workflow orchestration |
| LangChain | LLM integration |
| Groq | Large Language Model inference |
| AviationStack API | Flight information |
| Tavily API | Web search and research |
| PostgreSQL | Persistent data storage |
| Neon | Cloud PostgreSQL database |
| Psycopg | PostgreSQL connectivity |
| Psycopg Pool | Database connection pooling |
| HTML, CSS, JavaScript | Frontend development |
| Jinja2 | HTML templating |
| Docker | Containerization |
| Render | Cloud deployment |

---

## 🏗️ Project Structure

```text
tripweaver-ai/
│
├── app.py
├── backend.py
├── requirements.txt
├── Dockerfile
├── .dockerignore
├── .gitignore
├── README.md
│
├── templates/
│   └── index.html
│
└── static/
    ├── style.css
    └── script.js
```

---

## ⚙️ Installation and Setup

Follow these steps to run TripWeaver AI locally.

### 1. Clone the Repository

```bash
git clone https://github.com/B-Avinash06/tripweaver-ai.git
```

### 2. Navigate to the Project Directory

```bash
cd tripweaver-ai
```

### 3. Create a Conda Environment

```bash
conda create -n travel python=3.11
```

### 4. Activate the Environment

```bash
conda activate travel
```

### 5. Install Dependencies

```bash
pip install -r requirements.txt
```

### 6. Configure Environment Variables

Create a `.env` file in the project root directory.

Add the following variables:

```env
GROQ_API_KEY=your_groq_api_key
AVIATIONSTACK_API_KEY=your_aviationstack_api_key
TAVILY_API_KEY=your_tavily_api_key
DATABASE_URL=your_neon_postgresql_connection_string
DEFAULT_ORIGIN_IATA=BLR
```

Replace the placeholder values with your own API credentials and database connection string.

**Important:** Never upload your `.env` file or expose API keys and database credentials on GitHub.

### 7. Run the Application

```bash
python app.py
```

Open your browser and visit:

```text
http://127.0.0.1:8000/
```

---

## ☁️ Deployment

TripWeaver AI is deployed using **Render** with Docker.

The deployment setup includes:

- GitHub repository connected to Render.
- Dockerfile for building the application environment.
- Render environment variables for API credentials and database configuration.
- Neon PostgreSQL for persistent checkpoint storage.
- Automatic deployment when changes are pushed to the connected GitHub branch.

**Live Application:** https://tripweaver-ai-3je3.onrender.com

---

## 🗄️ Database and Persistence

TripWeaver AI uses Neon PostgreSQL with LangGraph's PostgreSQL checkpointer.

The checkpointer stores conversation state and checkpoint information, allowing the application to maintain conversation continuity using thread IDs.

Psycopg connection pooling is used to manage database connections more reliably.

---

## 🔮 Future Enhancements

- Improved flight and hotel search accuracy.
- Integration with additional travel APIs.
- Interactive maps and route visualization.
- More personalized travel recommendations.
- Enhanced budget optimization.
- Improved user authentication and profile management.

---

## 👨‍💻 Author

**B Avinash**

Artificial Intelligence and Machine Learning Student

- **GitHub:** [B-Avinash06](https://github.com/B-Avinash06)
- **Project Repository:** [TripWeaver AI](https://github.com/B-Avinash06/tripweaver-ai)
- **Live Demo:** [Try TripWeaver AI](https://tripweaver-ai-3je3.onrender.com)

---

## 📄 License

This project was developed for educational and portfolio purposes.

---

⭐ If you find this project interesting, feel free to explore the repository and try the live application!