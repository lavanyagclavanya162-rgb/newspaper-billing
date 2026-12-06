
from db import get_db_connection
from werkzeug.security import generate_password_hash

print("===== Create Owner Account =====")

owner_name = input("Enter owner full name: ")
username = input("Enter owner username: ")
password = input("Enter a strong owner password: ")
mobile_number = input("Enter mobile number (optional): ")

password_hash = generate_password_hash(password)

connection = get_db_connection()

if connection:
    cursor = connection.cursor()

    query = """
    INSERT INTO owners
    (owner_name, username, password_hash, mobile_number)
    VALUES (%s, %s, %s, %s)
    """

    try:
        cursor.execute(
            query,
            (
                owner_name,
                username,
                password_hash,
                mobile_number if mobile_number else None
            )
        )

        connection.commit()
        print("\nOwner account created successfully!")

    except Exception as e:
        connection.rollback()
        print("\nError:", e)

    finally:
        cursor.close()
        connection.close()

else:
    print("Database connection failed!")
