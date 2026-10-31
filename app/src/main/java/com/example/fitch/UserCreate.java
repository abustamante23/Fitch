package com.example.fitch;

public class UserCreate {
    private String email;
    private String display_name;
    private String password;

    public UserCreate(String email, String display_name, String password) {
        this.email = email;
        this.display_name = display_name;
        this.password = password;
    }

    public String getEmail() {
        return email;
    }

    public String getDisplayName() {
        return display_name;
    }

    public String getPassword() {
        return password;
    }
}
