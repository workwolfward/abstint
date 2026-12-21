// 除数为常量 0：必然出错。
int main() {
  int x;
  x = 5;
  return x / 0;      //@ expect: bug
}
