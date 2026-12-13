
/* =========================================
   TRIPWEAVER AI — FRONTEND JAVASCRIPT
========================================= */


// Store the current conversation thread
let currentThreadId = localStorage.getItem("travel_thread_id") || null;


// Store the latest generated itinerary
let latestAnswerMarkdown = "";


// =========================================
// QUICK PROMPTS
// =========================================

function setPrompt(text) {

    const input = document.getElementById("userInput");

    input.value = text;

    input.focus();

}


// =========================================
// LOADING STATE
// =========================================

function setLoading(isLoading) {

    const sendBtn = document.getElementById("sendBtn");

    const btnText = document.getElementById("btnText");

    const btnLoader = document.getElementById("btnLoader");


    sendBtn.disabled = isLoading;


    if (isLoading) {

        btnText.classList.add("hidden");

        btnLoader.classList.remove("hidden");

    } else {

        btnText.classList.remove("hidden");

        btnLoader.classList.add("hidden");

    }

}


// =========================================
// ERROR HANDLING
// =========================================

function showError(message) {

    const errorBox = document.getElementById("errorBox");

    errorBox.textContent = message;

    errorBox.classList.remove("hidden");

    errorBox.scrollIntoView({

        behavior: "smooth",

        block: "center"

    });

}


function hideError() {

    const errorBox = document.getElementById("errorBox");

    errorBox.classList.add("hidden");

    errorBox.textContent = "";

}


// =========================================
// DISPLAY GENERATED RESULT
// =========================================

function showResult(answer, threadId) {

    latestAnswerMarkdown = answer;


    const resultSection = document.getElementById("resultSection");

    const resultBox = document.getElementById("resultBox");

    const threadInfo = document.getElementById("threadInfo");


    // Render Markdown
    if (typeof marked !== "undefined") {

        resultBox.innerHTML = marked.parse(answer);

    } else {

        resultBox.textContent = answer;

    }


    // Display thread ID
    threadInfo.textContent = `Trip reference: ${threadId}`;


    // Show results
    resultSection.classList.remove("hidden");


    // Scroll to generated itinerary
    resultSection.scrollIntoView({

        behavior: "smooth",

        block: "start"

    });

}


// =========================================
// SEND TRAVEL REQUEST
// =========================================

async function sendMessage() {

    hideError();


    const input = document.getElementById("userInput");

    const message = input.value.trim();


    // Validate input
    if (!message) {

        showError("Please describe your travel plans first.");

        input.focus();

        return;

    }


    setLoading(true);


    // Hide previous results while generating a new plan
    document.getElementById("resultSection").classList.add("hidden");


    try {

        // Send request to FastAPI
        const response = await fetch("/api/travel", {

            method: "POST",

            headers: {

                "Content-Type": "application/json"

            },

            body: JSON.stringify({

                message: message,

                thread_id: currentThreadId

            })

        });


        // Read API response
        const data = await response.json();


        // Check for API errors
        if (!response.ok || !data.success) {

            throw new Error(

                data.error || "Unable to generate your travel plan."

            );

        }


        // Update conversation thread
        currentThreadId = data.thread_id;


        // Save thread ID in browser storage
        localStorage.setItem(

            "travel_thread_id",

            currentThreadId

        );


        // Display generated itinerary
        showResult(

            data.answer,

            data.thread_id

        );


    } catch (error) {

        console.error("Travel Planner Error:", error);


        showError(

            error.message || "Unable to connect to the server. Please try again."

        );


    } finally {

        setLoading(false);

    }

}


// =========================================
// COPY TRAVEL PLAN
// =========================================

async function copyResult() {

    if (!latestAnswerMarkdown) {

        showError("Generate a travel plan before copying.");

        return;

    }


    try {

        await navigator.clipboard.writeText(

            latestAnswerMarkdown

        );


        alert("Your travel plan has been copied!");


    } catch (error) {

        console.error("Clipboard Error:", error);

        showError("Could not copy the travel plan. Please try again.");

    }

}


// =========================================
// DOWNLOAD TRAVEL PLAN AS PDF
// =========================================

function downloadPDF() {

    const element = document.getElementById("pdfContent");


    if (!latestAnswerMarkdown) {

        showError("Generate a travel plan before downloading.");

        return;

    }


    if (typeof html2pdf === "undefined") {

        showError("PDF library could not load. Please refresh the page.");

        return;

    }


    const options = {

        margin: 10,

        filename: "TripWeaver-AI-Travel-Plan.pdf",

        image: {

            type: "jpeg",

            quality: 0.98

        },

        html2canvas: {

            scale: 2,

            useCORS: true,

            backgroundColor: "#ffffff"

        },

        jsPDF: {

            unit: "mm",

            format: "a4",

            orientation: "portrait"

        },

        pagebreak: {

            mode: ["avoid-all", "css", "legacy"]

        }

    };


    html2pdf()

        .set(options)

        .from(element)

        .save();

}


// =========================================
// KEYBOARD SHORTCUT
// =========================================

document.addEventListener("DOMContentLoaded", function () {

    const input = document.getElementById("userInput");


    input.addEventListener("keydown", function (event) {

        if (event.key === "Enter" && event.ctrlKey) {

            event.preventDefault();

            sendMessage();

        }

    });

});
