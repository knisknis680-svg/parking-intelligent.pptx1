
from flask import Flask, render_template_string

app = Flask(__name__)

@app.route("/")
def home():
    return """
    <html>
    <head>
        <title>ParkFlow</title>
        <style>
            body {
                background: #101827;
                color: white;
                font-family: Arial;
                text-align: center;
                padding: 60px;
            }
            h1 { color: #38bdf8; }
            .box {
                background: #1e293b;
                padding: 30px;
                border-radius: 15px;
                max-width: 500px;
                margin: auto;
            }
        </style>
    </head>
    <body>
        <div class="box">
            <h1>ParkFlow</h1>
            <h2>Smart Parking System</h2>
            <p>Welcome to our Intelligent Parking Application</p>
            <p>Parking Management Dashboard</p>
        </div>
    </body>
    </html>
    """

if __name__ == "__main__":
    app.run(debug=True)
