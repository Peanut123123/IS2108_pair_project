IS2108 Pair Project, AY2026/27 Semester 1
Online Pre-Order and Pickup Platform for Tuff'd
=========================================================

GROUP NUMBER
------------
PP30


GROUP MEMBERS
-------------
1. Lau Bo Lin
   Student number : A0315466B
   Email          : e1510835@u.nus.edu
   Contact number : +65 81268593

2. Davin Chan Wei Qi
   Student number : A0322271R
   Email          : e1525178@u.nus.edu
   Contact number : +65 85777857

Group leader: Davin Chan Wei Qi


DEMO VIDEO
----------
YouTube link: https://www.youtube.com/watch?v=lg8-CPVAtnY


WHAT IS IN THIS FOLDER
----------------------
orderingproj/        The Django project (run all commands from inside this folder)
  manage.py
  orderingproj/      Project settings and main URLs
  home/              Main hub page (links to the Online Store and the Staff Panel)
  storefront/        Customer home page
  accounts/          Customer registration, login and profiles
  orders/            Menu, cart, checkout, payment, orders, tracking, reviews,
                     support requests, and the M1 and M3 model integration
  menu/              Dishes and options, and the M2 model integration
  inventory/         Ingredients, recipes and stock
  adminpanel/        Custom staff panel (the default Django admin is not used)
  ml/notebooks/      Jupyter notebooks that train the three models
  ml/models/         Trained models saved with joblib (loaded by the app)
requirements.txt     Python packages
readme.txt           This file


SOFTWARE NEEDED
---------------
Python 3.12 or newer


HOW TO RUN THE WEB APPLICATION
------------------------------
1. Open a terminal in the parent folder (the folder that contains
   requirements.txt, readme.txt and orderingproj).

2. Create and activate a virtual environment.

   Windows:
       python -m venv venv
       venv\Scripts\activate

   macOS:
       python3 -m venv venv
       source venv/bin/activate

3. Install the packages.
       pip install -r requirements.txt

4. Go into the Django project folder.
       cd orderingproj

5. Create the database and load the demo menu, recipes and starting stock.
       python manage.py migrate
       python manage.py loaddata demo_data

   No database is included in this submission, so this step is needed.
   It creates db.sqlite3 inside orderingproj.

6. Create a manager account for the staff panel.
       python manage.py createsuperuser
   (Enter any username and a password. An email address is optional.)

7. Start the server.
       python manage.py runserver

8. Open http://127.0.0.1:8000/ in a web browser.


WHERE TO GO
-----------
Main hub page          http://127.0.0.1:8000/
Online store           http://127.0.0.1:8000/store/
Menu (ordering)        http://127.0.0.1:8000/orders/
Staff panel login      http://127.0.0.1:8000/staff/login/

Customers can register on the store, log in, or order as a guest with a
Singapore mobile number. Staff log in to the staff panel with the account from
step 6. See ACCOUNTS below for how to create each type of account.


ACCOUNTS
--------
No accounts come with the submission. Create them as follows.

Manager
    Created in step 6 with python manage.py createsuperuser.
    Log in at http://127.0.0.1:8000/staff/login/
    A Manager can use the whole staff panel.

Kitchen staff
    Log in to the staff panel as the Manager, open the Staff accounts page and
    create a Kitchen account. Then log in with it at the same staff login page.
    Kitchen staff can only use the order queue.

Customer
    Open http://127.0.0.1:8000/store/ and choose Create account.
    Customer passwords need at least 8 characters with upper- and lower-case
    letters and a special character.
    Customers can also order without an account as a guest, using a Singapore
    mobile number (8 digits starting with 8 or 9).


SPECIAL INSTRUCTIONS
--------------------
1. Always run the commands from inside the orderingproj folder (the folder
   that contains manage.py).

2. Using the store and the staff panel at the same time: use a normal window
   for the customer and a private (incognito) window for staff. Logging in to
   both in the same window logs the other one out.

3. To see an order move through its stages, place an order in the store, then
   press the status button for that order in the staff panel's order queue.
   The customer's tracking page updates every 30 seconds.

4. Stock: paying for an order takes its ingredients off stock in the Inventory
   page, and cancelling an order puts them back. To start again with clean
   orders and full stock, a Manager can use Reset data on the staff dashboard
   (type RESET to confirm).

5. Opening hours: the shop is open 11:00 a.m. to 9:00 p.m. every day by
   default, and pickup times are only offered while it is open. If the
   checkout says the shop is closed, a Manager can change the hours on the
   staff panel's Opening hours page.

6. Machine learning models: the three trained models load automatically from
   orderingproj/ml/models. No extra setup is needed. To retrain them, open the
   notebooks in orderingproj/ml/notebooks with Jupyter and run all cells.
   Managers can also retrain M1 and M3 from real orders on the staff panel's
   Models page once at least 30 suitable orders exist.

7. Automated tests (optional):
       python manage.py test
   A "RuntimeError: boom" message appears in the output on purpose. It comes
   from a test that checks the add-on suggestions still work when the model
   fails. The run should end with "OK".

8. The app uses Singapore time (Asia/Singapore) for pickup times and opening
   hours.
